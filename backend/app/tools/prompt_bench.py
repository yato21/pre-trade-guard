# START_MODULE_CONTRACT
#   PURPOSE: Замерить, как текст карточки читается человеком: латиница вне тикеров, внутренние
#     идентификаторы, рублёвая сумма, оговорка при вырожденных данных, длина и выдуманные числа.
#   SCOPE: Прогон по записанным заявкам текущей инструкцией, метрики по текстам и сводка; сравнение
#     с базовым артефактом прошлого прогона.
#   DEPENDS: M-LLM-ORCHESTRATOR, M-CHECK-SERVICE
#   LINKS: M-LLM-ORCHESTRATOR, V-M-LLM-ORCHESTRATOR
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   DEFAULT_OUTPUT - артефакт замера языка
#   DEFAULT_BASELINE - артефакт прошлого прогона для сравнения
#   DEFAULT_FIXTURES - каталог записанных ответов MCP
#   FIXTURE_DATE - дата снимков фикстур
#   INTERNAL_KEYS - имена полей ответа, которые не должны попадать в текст
#   LATIN_WORD - латинское слово в тексте
#   INTERNAL_ID - внутренний идентификатор вида RNFT_TQBR
#   SENTENCE_END - конец предложения без чисел с точкой и сокращений
#   COMMA_DECIMAL - десятичная запись с запятой: доказательство русской записи чисел
#   DECIMAL - число с точкой или запятой, чтобы не считать его концом предложения
#   RUBLE - признак рублёвой суммы в тексте
#   DEGENERATE - признак оговорки о вырожденных данных
#   DOT_DECIMAL - число с точкой в дробной части: для русского текста это ошибка записи
#   FIELD_PHRASES - служебные имена полей, которых в человеческом тексте быть не должно
#   ACTION_START - текст начинается с действия клиента, а не с «по итогам расчёта»
#   FORMAL_PHRASES - формальные обороты, из-за которых текст читается как выгрузка
#   split_sentences - разбить текст на предложения без сокращений и дробей
#   text_metrics - метрики одного текста
#   summarize - сводка по набору метрик
#   run_current - прогон текущей инструкцией
#   metrics_from_artifact - метрики по текстам прошлого артефакта
#   main - CLI
# END_MODULE_MAP
"""Замер языка текста карточки: до и после правки инструкции.

Прогон детерминирован по данным: числа берутся из записанных ответов MCP, меняется только текст
модели. Артефакт хранит оба набора метрик, чтобы сравнение было проверяемым.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import hashlib
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

from app.api.schemas import CheckRequest
from app.config import BACKEND_ROOT, REPO_ROOT, load_env_file
from app.llm.client import create_llm_client, parse_timeout
from app.llm.orchestrator import derived_numbers, numbers_in_payload, numbers_in_text
from app.service.check_service import CheckService
from app.tools.bench_latency import FixtureClient, fixture_cases

# Артефакт по умолчанию — исторический замер C-015. Эксперименты и новые прогоны обязаны указывать
# `--output`: иначе команда из доказательства перезапишет чужой артефакт.
DEFAULT_OUTPUT = BACKEND_ROOT / "artifacts" / "prompt-bench-c015.json"
DEFAULT_FIXTURES = BACKEND_ROOT / "tests" / "fixtures"
DEFAULT_BASELINE = BACKEND_ROOT / "artifacts" / "narrative-c012-nemotron.json"
FIXTURE_DATE = date(2026, 11, 17)

# Поля ответа, имена которых не должны появляться в человеческом тексте.
INTERNAL_KEYS: tuple[str, ...] = (
    "bestBid",
    "bestAsk",
    "spreadBps",
    "queueAheadLots",
    "volumeToPriceLots",
    "totalBps",
    "totalRub",
    "lotSize",
    "classCode",
    "instrumentUid",
    "estimated",
    "snapshotAt",
)
LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,}")
INTERNAL_ID = re.compile(r"\b[A-Z]{3,}_[A-Z]{2,}\b")
# Конец предложения — точка, вопросительный или восклицательный знак, после которого начинается
# новая фраза: заглавная буква, кавычка или цифра. Точка в сокращении («б.п.», «т.е.») перед строчной
# буквой концом фразы не считается — иначе длина текста завышается (нашло ревью C-044).
SENTENCE_END = re.compile('[.!?]+(?=\\s+[А-ЯЁA-Z«"(\\d]|\\s*$)')


def split_sentences(text: str) -> list[str]:
    """Разбить текст на предложения, не считая сокращения и десятичные дроби концом фразы."""
    protected = DECIMAL.sub("N", text)
    return [part for part in SENTENCE_END.split(protected) if part.strip()]


DECIMAL = re.compile(r"\d+[.,]\d+")
RUBLE = re.compile(r"(₽|руб|коп)", re.IGNORECASE)
DEGENERATE = re.compile(r"(портфел|песочниц|не отража|вырожден)", re.IGNORECASE)
DOT_DECIMAL = re.compile(r"\d\.\d")
COMMA_DECIMAL = re.compile(r"\d,\d")
ACTION_START = re.compile(r"^\s*(Покупаете|Продаёте|Покупка|Продажа)", re.IGNORECASE)
# Формальные обороты, из-за которых текст читается как выгрузка, а не как реплика.
FORMAL_PHRASES = (
    "стоимость заявки",
    "по итогам расчёта",
    "в результате проверки",
    "исполнение как есть",
)
# Служебные имена полей, которые модель не должна произносить в человеческом тексте.
FIELD_PHRASES = (
    "объём покрытия",
    "уровень достаточности",
    "totalBps",
    "asIs",
)


# START_CONTRACT: text_metrics
#   PURPOSE: Посчитать метрики читаемости одного текста.
#   INPUTS: { text: str - текст модели, tickers: Iterable[str] - допустимые тикеры,
#             degenerate: bool - есть ли вырожденное значение в данных }
#   OUTPUTS: { dict - латиница, идентификаторы, рубли, оговорка, длина }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: text_metrics
def text_metrics(text: str, tickers: Iterable[str] = (), degenerate: bool = False) -> dict[str, Any]:
    allowed = {ticker.upper() for ticker in tickers}
    latin = [
        word for word in LATIN_WORD.findall(text)
        if word.upper() not in allowed and not word.isupper()
    ]
    internal = [key for key in INTERNAL_KEYS if key.lower() in text.lower()]
    identifiers = INTERNAL_ID.findall(text)
    # Числа вида «286.00» не должны считаться концом предложения.
    sentences = split_sentences(text)
    paragraphs = [part for part in text.split("\n\n") if part.strip()]
    return {
        "latinOutsideTickers": latin,
        "internalKeys": internal,
        "internalIds": identifiers,
        "hasRuble": bool(RUBLE.search(text)),
        "hasDegenerateCaveat": bool(DEGENERATE.search(text)) if degenerate else None,
        "sentences": len(sentences),
        "paragraphs": len(paragraphs),
        "fieldPhrases": [phrase for phrase in FIELD_PHRASES if phrase.lower() in text.lower()],
        "formalPhrases": [phrase for phrase in FORMAL_PHRASES if phrase.lower() in text.lower()],
        "startsWithAction": bool(ACTION_START.match(text)),
        "numbersUsed": len(numbers_in_text(text)),
        "dotDecimals": len(DOT_DECIMAL.findall(text)),
        "commaDecimals": len(COMMA_DECIMAL.findall(text)),
        "length": len(text),
        "clean": not latin and not internal and not identifiers,
    }


# START_CONTRACT: summarize
#   PURPOSE: Свести метрики набора в доли и медианы для сравнения до и после.
#   INPUTS: { rows: Sequence[Mapping] - строки с метриками }
#   OUTPUTS: { dict - доли и медианы }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: summarize
def summarize(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    texts = [
        row for row in rows
        if row.get("text") is not None and row.get("usable", True)
    ]
    total = len(texts)
    if total == 0:
        return {"texts": 0, "usableTexts": 0, "degradedTexts": len(rows)}
    clean = sum(1 for row in texts if row["metrics"]["clean"])
    ruble = sum(1 for row in texts if row["metrics"]["hasRuble"])
    degenerate_rows = [row for row in texts if row["metrics"]["hasDegenerateCaveat"] is not None]
    caveted = sum(1 for row in degenerate_rows if row["metrics"]["hasDegenerateCaveat"])
    sentences = sorted(row["metrics"]["sentences"] for row in texts)
    invented = sum(1 for row in texts if row.get("invented"))
    single_paragraph = sum(1 for row in texts if row["metrics"].get("paragraphs", 1) == 1)
    comma_numbers = sum(1 for row in texts if row["metrics"].get("dotDecimals", 1) == 0)
    field_phrases = sum(1 for row in texts if row["metrics"].get("fieldPhrases"))
    formal = sum(1 for row in texts if row["metrics"].get("formalPhrases"))
    action = sum(1 for row in texts if row["metrics"].get("startsWithAction"))
    return {
        "texts": total,
        "usableTexts": total,
        "degradedTexts": len(rows) - total,
        "cleanShare": round(clean * 100 / total),
        "rubleShare": round(ruble * 100 / total),
        "degenerateCaveatShare": round(caveted * 100 / len(degenerate_rows)) if degenerate_rows else None,
        "inventedTexts": invented,
        # Считаем по всем строкам: `texts` уже отфильтрован по пригодности, и счётчик всегда был бы нулём.
        "rejectedByGatesTexts": sum(1 for row in rows if row.get("degraded")),
        "sentencesMedian": sentences[len(sentences) // 2],  # верхняя медиана: замер исторический, не меняем
        # Записи старого артефакта этих полей не знают: считаем их отсутствие как «не измерено».
        "singleParagraphShare": round(single_paragraph * 100 / total),
        "commaNumbersShare": round(comma_numbers * 100 / total),
        "fieldPhraseTexts": field_phrases,
        "formalPhraseTexts": formal,
        "actionStartShare": round(action * 100 / total),
        "numbersMedian": sorted(row["metrics"].get("numbersUsed", 0) for row in texts)[total // 2],
    }


# START_CONTRACT: run_current
#   PURPOSE: Прогнать записанные заявки текущей инструкцией и собрать тексты с метриками.
#   INPUTS: { requests: int - сколько заявок, fixtures: Path - ответы MCP, model_client: Any }
#   OUTPUTS: { list[dict] - строки артефакта }
#   SIDE_EFFECTS: [вызовы модели, вызовы MCP через записанные ответы]
# END_CONTRACT: run_current
async def run_current(requests: int, fixtures: Path, model_client: Any) -> list[dict[str, Any]]:
    cases = fixture_cases(fixtures)
    rows: list[dict[str, Any]] = []
    for index in range(requests):
        body, payloads = cases[index % len(cases)]
        service = CheckService(client=FixtureClient(payloads), today=FIXTURE_DATE)
        response = await service.check(CheckRequest(**body))
        payload = response.model_dump(by_alias=True, mode="json")
        result = await service.narrative(CheckRequest(**body), model_client)
        ticker = str(payload.get("instrument", {}).get("ticker") or "")
        flags = payload.get("flags") or []
        share_values = [
            float(value)
            for flag in flags
            for value in (flag.get("values") or [])
            if isinstance(value, (int, float))
        ]
        degenerate = any(value > 100 for value in share_values)
        allowed = numbers_in_payload(payload) | numbers_in_payload({"derived": derived_numbers(payload)})
        # Числа считаем так же, как ворота: законные округления разрешены, иначе метрика
        # объявляет выдумкой читаемую форму того же расчёта (ложное срабатывание замера).
        # Когда проверка отклонила текст, в артефакт идут именно её числа.
        from app.llm.orchestrator import allowed_with_roundings

        allowed_rounded = allowed_with_roundings(allowed)
        rejected_by_gates = sorted(numbers_in_text(result.text) - allowed_rounded)
        invented = sorted(result.invented_numbers) or rejected_by_gates
        # Любая деградация означает шаблон, а не текст модели: в метрики языка он не идёт.
        usable = not result.degraded
        rows.append(
            {
                "case": body["instrument"]["ticker"],
                "text": result.text,
                "degraded": result.degraded,
                "reason": result.reason,
                "usable": usable,
                "invented": invented,
                "rejectedByGates": rejected_by_gates,
                "metrics": text_metrics(result.text, [ticker], degenerate),
            }
        )
    return rows


# START_CONTRACT: metrics_from_artifact
#   PURPOSE: Посчитать метрики языка по текстам прошлого артефакта, чтобы сравнение было честным.
#   INPUTS: { path: Path - артефакт прошлого прогона }
#   OUTPUTS: { list[dict] - строки с текстами и метриками или пустой список }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: metrics_from_artifact
def metrics_from_artifact(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    artifact = json.loads(path.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    # Прошлые артефакты писали тексты в двух формах: `results` и `current.rows`.
    for item in artifact.get("results") or artifact.get("current", {}).get("rows") or []:
        text = item.get("text") or ""
        if not text:
            continue
        rows.append(
            {
                "case": item.get("case") or item.get("instrument"),
                "text": text,
                "degraded": item.get("degraded"),
                "reason": item.get("reason"),
                # Текст, заменённый шаблоном, не считаем текстом модели и в метрики не берём.
                "usable": not item.get("degraded"),
                "invented": item.get("invented") or [],
                "metrics": text_metrics(
                    text,
                    [str(item.get("case") or item.get("instrument") or "")],
                    bool(item.get("degenerate")),
                ),
            }
        )
    return rows


# START_CONTRACT: main
#   PURPOSE: Разобрать аргументы, прогнать замер и записать артефакт с двумя наборами метрик.
#   INPUTS: { argv: Sequence[str] | None }
#   OUTPUTS: { int - код возврата }
#   SIDE_EFFECTS: [вызовы модели, запись артефакта, вывод в stderr]
# END_CONTRACT: main
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=20)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument(
        "--variant",
        default="current",
        help="вариант инструкции для эксперимента с длиной: current | brief | prototype",
    )
    args = parser.parse_args(argv)

    from app.llm import orchestrator
    from app.llm.prompt_variants import get_variant

    try:
        variant = get_variant(args.variant)
    except KeyError as error:
        print(str(error).strip("'"), file=sys.stderr)
        return 2
    orchestrator.SYSTEM_PROMPT = variant.prompt
    orchestrator.STYLE_EXAMPLE = variant.style

    env = dict(load_env_file(REPO_ROOT / ".env"))
    env.update(os.environ)
    model = create_llm_client(
        base_url=env.get("LLM_BASE_URL"),
        model=env.get("LLM_MODEL"),
        timeout_seconds=parse_timeout(env.get("LLM_TIMEOUT")),
        api_key=env.get("LLM_API_KEY"),
    )
    if model is None:
        print("модель не настроена: замер не выполнен", file=sys.stderr)
        return 1

    rows = asyncio.run(run_current(args.requests, args.fixtures, model))
    baseline_rows = metrics_from_artifact(args.baseline)
    summary = summarize(rows)
    # Если модель не ответила ни разу, замер не состоялся: это должно быть видно в артефакте.
    reasons = sorted({str(row.get("reason")) for row in rows if row.get("reason")})
    artifact = {
        "date": FIXTURE_DATE.isoformat(),
        "runAt": datetime.now(UTC).isoformat(),
        "promptHash": hashlib.sha256(variant.prompt.encode("utf-8")).hexdigest()[:16],
        "model": getattr(model, "model", None),
        "prompt": f"plain-language/{variant.name}",
        "variant": variant.name,
        "variantIdea": variant.idea,
        "status": "ok" if summary.get("usableTexts", 0) > 0 else "no-usable-texts",
        "reasons": reasons,
        "current": {"rows": rows, "summary": summary},
        "baseline": {"rows": baseline_rows, "summary": summarize(baseline_rows)},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"после: {artifact['current']['summary']}\nдо: {artifact['baseline']['summary']}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
