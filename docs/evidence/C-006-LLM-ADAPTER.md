# C-006-LLM-ADAPTER — доказательства

Дата: 25.11.2026. Изменение: [C-006-LLM-ADAPTER](../../.grace/changes/archive/C-006-LLM-ADAPTER/spec.xml).

## Что изменено

- `backend/app/llm/client.py` — асинхронный адаптер OpenAI-совместимого `chat/completions`:
  `LLMClient.complete(messages, tools)`, разбор `content` и нескольких `tool_calls`,
  `arguments` строкой-JSON или объектом, `finish_reason`, `usage`.
- Конфигурация из окружения: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_TIMEOUT`.
  Без URL или модели клиент не создаётся; пустой ключ допустим и не отправляет `Authorization`.
- Типизированные ошибки: `LLMTimeout`, `LLMUnavailable`, `LLMRateLimited`, `LLMProtocolError`,
  `LLMAuthenticationError`, `LLMValidationError`. Ключ не попадает в `repr` и тексты ошибок.
- `FakeLLM` — очередь ответов и исключений, запись `messages/tools`, восстановление очереди
  по `reset()`; `FakeLLMResponse` совместим с `LLMResponse`.
- `.env.example` — имена LLM-переменных без значений.
- Durable-анкоры: `M-LLM-CLIENT` в графе, `V-M-LLM-CLIENT` в верификации.

## Что было в черновике и исправлено

Черновик от 25.11 проходил только 22 теста и не проходил `grace lint`. Найдено и исправлено:

- `get_client()` передавал `LLM_API_KEY is not None` в `timeout_seconds` вместо `LLM_TIMEOUT`.
- Битый JSON в `arguments` молча превращался в `{"raw": args}` вместо `LLMProtocolError`.
- 429 и 5xx были одним типом ошибки; 429 получил отдельный `LLMRateLimited`.
- Не было проверки `message`, `function`, имени функции и типа `arguments`.
- `FakeLLM` не умел отдавать ошибки, а `reset()` не возвращал очередь.
- Лишний импорт `McpDown`/`McpTimedOut` из `app.service.errors` связывал адаптер с сервисом.
- Markup: русские имена полей контракта, смещённые маркеры `START_CONTRACT`, неполный `MODULE_MAP`.

Три ранее удалённых теста восстановлены: таймаут, `arguments` строкой, запись вызова FakeLLM.

## Гейты

```text
cd backend && pytest -q tests/test_llm_client.py tests/test_llm_fake.py
37 passed

python3 scripts/check_no_advice.py
Рекомендательных формулировок нет: проверено 2 каталога.

grace lint --path . --change C-006-LLM-ADAPTER --assertions target --run-commands
2/2 commands passed; Errors: 0

grace lint --path . --change C-006-LLM-ADAPTER --assertions final --run-commands
2/2 commands passed; Errors: 0
```

## Полный прогон и ограничение окружения

```text
cd backend && pytest -q --ignore=tests/test_api.py --ignore=tests/test_health.py \
  --ignore=tests/test_live_order.py --ignore=tests/test_orders_api.py
191 passed, 3 failed
```

Три падения — устаревшие `tests/test_docs.py` под новый README (были до изменения).
Четыре API-файла не собираются на локальном FastAPI 0.165: `app.add_event_handler` удалён
в новой версии. Это расхождение окружения, не адаптера. Полный прогон нужно повторить
на закреплённой версии FastAPI проекта; локально он заблокирован этими двумя причинами.

## Границы

Адаптер не выполняет `tool_calls`, не крутит цикл, не пишет системный промпт, не проверяет
числа и не собирает шаблонный текст. Оркестрация, лимит вызовов и фолбэк — отдельная часть C-006.
Контракт `/check`, фронтенд и `.grace/context` не менялись.
