# START_MODULE_CONTRACT
#   PURPOSE: Приёмочный прогон текста расследования («Что могло повлиять») на записанных ответах MCP
#     и живой модели: правила стиля, русские числа, отказ от выдуманных чисел.
#   SCOPE: Прогон расследования по кейсам манифеста с аномалиями, метрики текста и запись артефакта.
#     Пороги аномалий и промпты здесь не меняются.
#   DEPENDS: M-INVESTIGATION, M-LLM-ORCHESTRATOR, M-CHECK-SERVICE
#   LINKS: M-INVESTIGATION, V-M-INVESTIGATION
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   DEFAULT_FIXTURES - каталог записанных ответов MCP
#   DEFAULT_OUTPUT - артефакт приёмочного прогона
#   FIXTURE_DATE - дата снимков фикстур
#   DEFAULT_ANOMALY - вид синтетической аномалии для замера текста
#   log - логгер прогона
#   run_acceptance - прогнать расследование по кейсам и записать артефакт
#   main - CLI
# END_MODULE_MAP
"""Приёмочный прогон текста расследования.

Данные берутся из записанных ответов MCP, текст — от живой модели из окружения. Правила (две-три
фразы, русские числа, отсутствие служебных имён) и проверка чисел считаются кодом, поэтому результат
воспроизводим по данным и зависит только от модели.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import structlog

from app.api.schemas import CheckRequest
from app.config import BACKEND_ROOT, REPO_ROOT, load_env_file
from app.llm.client import create_llm_client, parse_timeout
from app.llm.investigation import INVESTIGATION_PROMPT, WRITER_PROMPT, run_investigation
from app.llm.orchestrator import ToolResult
from app.service.check_service import CheckService
from app.tools.bench_latency import FixtureClient, fixture_cases
from app.tools.prompt_bench import FIELD_PHRASES, FORMAL_PHRASES, text_metrics

log = structlog.get_logger("tools.investigation_bench")

DEFAULT_FIXTURES = BACKEND_ROOT / "tests" / "fixtures"
DEFAULT_OUTPUT = BACKEND_ROOT / "artifacts" / "investigation-c044.json"
FIXTURE_DATE = date(2026, 11, 17)
# В записанных ответах после C-039 аномалий нет (пороги калибровались до смены базы доли), поэтому
# для замера текста берём синтетическую аномалию поверх фикстуры: числа — из её же стакана.
DEFAULT_ANOMALY = "spread"


def _prompt_hash() -> str:
    return hashlib.sha256((WRITER_PROMPT + INVESTIGATION_PROMPT).encode("utf-8")).hexdigest()


def _summary(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    usable = [row for row in rows if row["usable"]]
    texts = [row["text"] for row in usable]
    total = len(usable)
    base: dict[str, Any] = {
        "texts": len(rows),
        "usableTexts": total,
        "degradedTexts": len(rows) - total,
        "inventedTexts": sum(1 for row in rows if row["invented"]),
    }
    if total == 0:
        return base
    sentences = sorted(row["metrics"]["sentences"] for row in usable)
    lengths = sorted(len(text) for text in texts)
    base.update(
        {
            "sentencesMedian": int(round(statistics.median(sentences))),
            "sentencesMax": sentences[-1],
            "lengthMedian": int(round(statistics.median(lengths))),
            "lengthMax": lengths[-1],
            # Русская запись чисел — это отсутствие точек в дробях И хотя бы одна запятая там,
            # где дроби вообще есть: одна только проверка точек ничего не доказывает (ревью C-044).
            "russianNumbersShare": round(
                sum(1 for row in usable if row["metrics"]["dotDecimals"] == 0) * 100 / total
            ),
            "commaDecimalsShare": round(
                sum(1 for row in usable if row["metrics"]["commaDecimals"] > 0) * 100 / total
            ),
            "fieldPhraseTexts": sum(1 for row in usable if row["metrics"]["fieldPhrases"]),
            "formalPhraseTexts": sum(1 for row in usable if row["metrics"]["formalPhrases"]),
        }
    )
    return base


# START_CONTRACT: run_acceptance
#   PURPOSE: Прогнать текст расследования по кейсам с аномалиями и записать артефакт с метриками.
#   INPUTS: { requests: int - сколько прогонов на кейс, cases: Sequence[str] | None - тикеры или кейсы,
#             fixtures: Path - каталог записанных ответов, output: Path - путь артефакта,
#             model_client: Any - клиент модели или None }
#   OUTPUTS: { dict - артефакт прогона }
#   SIDE_EFFECTS: [вызовы модели, запись артефакта]
# END_CONTRACT: run_acceptance
def _synthetic_anomalies(payload: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    """Аномалия для замера: числа берём из снимка фикстуры, чтобы проверка чисел была честной."""
    book = payload.get("book") or {}
    spread = book.get("spreadBps")
    mid = book.get("mid")
    if kind == "spread":
        return [
            {
                "kind": "spread_skew",
                "severity": "warning",
                "actual": spread,
                "threshold": 2.0,
                "window": "стакан на момент проверки",
                "message": f"Спред {spread} б.п. шире обычного при середине {mid}.",
            }
        ]
    return [
        {
            "kind": "price_move",
            "severity": "warning",
            "actual": spread,
            "threshold": 1.5,
            "window": "минутные свечи вокруг проверки",
            "message": f"Цена ушла от середины {mid} сильнее обычного хода.",
        }
    ]


async def run_acceptance(
    requests: int,
    cases: Sequence[str] | None,
    fixtures: Path,
    output: Path,
    model_client: Any = None,
    anomaly_kind: str = DEFAULT_ANOMALY,
) -> dict[str, Any]:
    env = dict(load_env_file(REPO_ROOT / ".env"))
    env.update(os.environ)
    llm = model_client
    if llm is None:
        llm = create_llm_client(
            base_url=env.get("LLM_BASE_URL"),
            model=env.get("LLM_MODEL"),
            timeout_seconds=parse_timeout(env.get("LLM_TIMEOUT")),
            api_key=env.get("LLM_API_KEY"),
        )

    selected = set(cases) if cases else None
    rows: list[dict[str, Any]] = []
    for index, (body, payloads) in enumerate(fixture_cases(fixtures), start=1):
        ticker = str(body.get("instrument", {}).get("ticker") or "")
        name = f"{ticker}-{body.get('quantity')}"
        label = f"{index}-{name}"
        if selected and ticker not in selected and name not in selected and label not in selected:
            continue
        for _ in range(requests):
            row = await _run_case(index, name, body, payloads, llm, anomaly_kind)
            if row is not None:
                rows.append(row)

    artifact = {
        "runAt": datetime.now(timezone.utc).isoformat(),
        "promptHash": _prompt_hash(),
        "fixtures": str(fixtures.relative_to(BACKEND_ROOT)),
        "date": FIXTURE_DATE.isoformat(),
        "anomaly": anomaly_kind,
        "rows": rows,
        "summary": _summary(rows),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(artifact, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return artifact


async def _run_case(
    index: int,
    name: str,
    body: dict[str, Any],
    payloads: dict[str, Any],
    llm: Any,
    anomaly_kind: str,
) -> dict[str, Any] | None:
    """Один прогон расследования на снимке фикстуры и синтетической аномалии."""
    client = FixtureClient(payloads)
    service = CheckService(client=client, today=FIXTURE_DATE)
    response = await service.check(CheckRequest(**body))
    payload = response.model_dump(by_alias=True, mode="json")
    anomalies = _synthetic_anomalies(payload, anomaly_kind)
    # Аномалии попадают в payload: продовая проверка чисел берёт разрешённые значения из ответа,
    # и замер должен видеть те же данные, что клиент.
    payload["anomalies"] = anomalies

    async def call_tool(tool: str, arguments: dict[str, Any]) -> ToolResult:
        result = await client.call_tool(tool, arguments)
        return ToolResult(data=result.data, cached=result.cached)

    outcome = await run_investigation(llm, call_tool, payload, anomalies)
    text = outcome.text or ""
    ticker = str((payload.get("instrument") or {}).get("ticker") or "")
    metrics = text_metrics(text, [ticker])
    return {
        "case": f"{index}-{name}",
        "anomalies": [item.get("kind") for item in anomalies],
        "text": text,
        "degraded": outcome.degraded,
        "reason": outcome.reason,
        "usable": not outcome.degraded and bool(text),
        # Проверку чисел ведёт продовый путь расследования: его результат и берём.
        "invented": sorted(outcome.invented_numbers),
        "metrics": metrics,
        "fieldPhrases": [phrase for phrase in FIELD_PHRASES if phrase.lower() in text.lower()],
        "formalPhrases": [phrase for phrase in FORMAL_PHRASES if phrase.lower() in text.lower()],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Прогон текста расследования на записанных ответах MCP")
    parser.add_argument("--requests", type=int, default=2, help="сколько прогонов на кейс")
    parser.add_argument("--case", action="append", help="тикер или имя кейса (можно несколько)")
    parser.add_argument("--anomaly", default=DEFAULT_ANOMALY, choices=("spread", "price"))
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    try:
        artifact = asyncio.run(
            run_acceptance(args.requests, args.case, args.fixtures, args.output, anomaly_kind=args.anomaly)
        )
    except Exception as error:  # noqa: BLE001 - CLI обязан сказать, почему прогон не состоялся
        print(f"Прогон не состоялся: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    summary = artifact["summary"]
    print(
        f"кейсов {len(artifact['rows'])}: пригодных {summary['usableTexts']}, "
        f"деградаций {summary['degradedTexts']}, выдуманных {summary['inventedTexts']}"
    )
    print(f"артефакт: {args.output}")
    if not artifact["rows"]:
        print("Ни один кейс не выбран: проверьте --case.", file=sys.stderr)
        return 1
    # Полная деградация модели — это провал прогона, а не успех: ворота должны это видеть.
    if summary["usableTexts"] * 5 < len(artifact["rows"]) * 4:
        print("Слишком много деградаций: проверьте доступ к модели.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
