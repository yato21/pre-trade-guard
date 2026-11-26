# fix: замеры LLM-пути — бюджет по первому токену

Дата: 26.11.2026. Обоснование [ADR-0014](../decisions/0014-llm-model-budget.md). Прямое измерение,
без бандла `C-*`.

Живые числа перенесены в [state.md](../state.md); здесь — методика, чтобы замер можно было повторить.

## Почему отдельным скриптом

Адаптер просит `stream: False` и получает ответ целиком, поэтому время до первого токена через него
не снять. Замер шёл прямым потоковым запросом к провайдеру; стриминг в адаптере — работа C-012.

## Как воспроизвести

```bash
cd backend && python3 -u - <<'PY'
import json, os, statistics, time, httpx
from pathlib import Path

env = {}
for line in Path("../.env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, _, v = line.partition("=")
        env[k.strip()] = v.strip()

URL = env["LLM_BASE_URL"].rstrip("/") + "/chat/completions"
H = {"Authorization": f"Bearer {env['LLM_API_KEY']}", "Content-Type": "application/json"}
MODEL = "nvidia/nemotron-3.5-lightning:free"
PROMPT = ("Данные расчёта: RNFT, покупка 100 лотов, VWAP 87.35, проскальзывание 21.9 б.п., "
          "IS 22.4 б.п., запас под ГО 18%, альтернатива 87.20. Сформулируй три предложения. "
          "Не добавляй чисел, которых нет в данных.")

def once(client):
    body = {"model": MODEL, "messages": [{"role": "user", "content": PROMPT}],
            "max_tokens": 220, "temperature": 0, "stream": True,
            "reasoning": {"enabled": False}}
    t0, ttft, total = time.perf_counter(), None, None
    with client.stream("POST", URL, json=body, headers=H) as r:
        for line in r.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                total = time.perf_counter() - t0
                break
            delta = ((json.loads(payload).get("choices") or [{}])[0].get("delta") or {})
            if ttft is None and (delta.get("content") or delta.get("tool_calls")):
                ttft = time.perf_counter() - t0
    return ttft, total

with httpx.Client(timeout=60) as client:
    rows = [once(client) for _ in range(10)]

ttfts = sorted(r[0] * 1000 for r in rows)
totals = sorted(r[1] * 1000 for r in rows)
print("TTFT p50/p95:", statistics.median(ttfts), ttfts[int(len(ttfts)*0.95)-1])
print("полный ответ p50:", statistics.median(totals))
PY
```

Параметры: `temperature 0`, `reasoning: {enabled: false}`, `max_tokens 220`, 10 прогонов.
Модель — `nvidia/nemotron-3.5-lightning:free` через OpenAI-совместимый OpenRouter.

## Результаты

| Метрика | p50 | p95 | Минимум | Максимум |
| --- | --- | --- | --- | --- |
| Время до первого токена | 630 мс | 921 мс | 543 мс | 993 мс |
| Полный ответ | 1 278 мс | — | 1 044 мс | 2 539 мс |

Дополнительно, тем же ключом и моделью:

- tool-call (8 прогонов, без стриминга): p50 585 мс, p95 684 мс, все вызовы вернули
  `get_orderbook({"ticker": "SBER"})`;
- ограничение `max_tokens 120` не сократило ответ: модель сама останавливается на ~87 токенах,
  поэтому рычаг — только reasoning;
- `baidu/ernie-5.5-flash-preview` требует reasoning: на попытку отключить провайдер отвечает
  `400 Reasoning is mandatory for this endpoint`, простой ответ 1 791 мс.

## Ограничения замера

- Один ключ, один провайдер, бесплатный тариф. Выбросы полного ответа (до 9,6 с в другом прогоне)
  приходят со стороны провайдера: запросы стоят в общей очереди.
- Бесплатные модели ограничены 50 запросами в сутки на аккаунт (`free-models-per-day`),
  поэтому замер — разовый, а не серия по нескольким моделям.
- Промпт один и короткий (данные расчёта по RNFT). Другая длина входа сдвинет цифры, но не вывод:
  время определяется провайдером и режимом reasoning.
