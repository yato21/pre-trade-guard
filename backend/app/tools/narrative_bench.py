# START_MODULE_CONTRACT
#   PURPOSE: Приёмочный прогон текста карточки на записанных ответах MCP и живой модели: числа из
#     фикстур, текст от модели, проверка чисел кодом.
#   SCOPE: Прогон по заявкам манифеста, запись артефакта с метриками и текстами, проверка шаблона
#     при выключенной модели.
#   DEPENDS: M-LLM-ORCHESTRATOR, M-LLM-CLIENT, M-CHECK-SERVICE
#   LINKS: M-LLM-ORCHESTRATOR, V-M-LLM-ORCHESTRATOR
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   DEFAULT_OUTPUT - артефакт приёмочного прогона
#   DEFAULT_FIXTURES - каталог записанных ответов MCP
#   FIXTURE_DATE - дата снимков фикстур
#   log - логгер прогона
#   run_acceptance - прогон по заявкам и запись артефакта
#   main - CLI
# END_MODULE_MAP
"""Приёмочный прогон текста карточки.

Числа берутся из записанных ответов MCP, текст — от живой модели из окружения, проверка чисел
выполняется кодом. Прогон детерминирован по данным и зависит только от модели, поэтому результат
воспроизводим: та же команда на тех же фикстурах даёт те же числа заявок.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any, Sequence

import structlog

from app.api.schemas import CheckRequest
from app.config import BACKEND_ROOT, REPO_ROOT, load_env_file
from app.llm.client import create_llm_client, parse_timeout
from app.llm.orchestrator import (
    numbers_in_payload,
    numbers_in_text,
    project_payload,
    run_narrative,
    ToolResult,
)
from app.service.check_service import CheckService
from app.tools.bench_latency import FixtureClient, fixture_cases

log = structlog.get_logger("tools.narrative_bench")

DEFAULT_FIXTURES = BACKEND_ROOT / "tests" / "fixtures"
DEFAULT_OUTPUT = BACKEND_ROOT / "artifacts" / "narrative-c012.json"
FIXTURE_DATE = date(2026, 11, 17)


def _percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))
    return round(ordered[index], 1)


# START_CONTRACT: run_acceptance
#   PURPOSE: Прогнать заявки манифеста через оркестратор с живой моделью и записать артефакт.
#   INPUTS: { requests: int - сколько заявок взять, fixtures: Path - каталог записанных ответов,
#             output: Path - путь артефакта, model_client: Any - клиент модели или None }
#   OUTPUTS: { dict - артефакт прогона }
#   SIDE_EFFECTS: [вызовы модели, запись артефакта]
# END_CONTRACT: run_acceptance
async def run_acceptance(
    requests: int,
    fixtures: Path,
    output: Path,
    model_client: Any = None,
) -> dict[str, Any]:
    env = dict(load_env_file(REPO_ROOT / ".env"))
    env.update(os.environ)
    llm = model_client
    if llm is None and not env.get("TINVEST_NO_MODEL"):
        llm = create_llm_client(
            base_url=env.get("LLM_BASE_URL"),
            model=env.get("LLM_MODEL"),
            timeout_seconds=parse_timeout(env.get("LLM_TIMEOUT")),
            api_key=env.get("LLM_API_KEY"),
        )

    async def run_case(body: dict[str, Any], payloads: dict[str, Any], model: Any) -> dict[str, Any]:
        client = FixtureClient(payloads)
        service = CheckService(client=client, today=FIXTURE_DATE)
        response = await service.check(CheckRequest(**body))
        payload = response.model_dump(by_alias=True, mode="json")

        async def call_tool(name: str, arguments: dict[str, Any]) -> ToolResult:
            result = await client.call_tool(name, arguments)
            return ToolResult(data=result.data, cached=result.cached)

        result = await run_narrative(model, call_tool, payload)
        return {
            "instrument": body["instrument"]["ticker"],
            "direction": body["direction"],
            "quantity": body["quantity"],
            "degraded": result.degraded,
            "reason": result.reason,
            "modelCalls": result.model_calls,
            "ttftMs": round(result.ttft_ms, 1) if result.ttft_ms is not None else None,
            "elapsedMs": round(result.elapsed_ms, 1) if result.elapsed_ms is not None else None,
            "tools": [source["tool"] for source in result.sources],
            # Источник текста виден отдельно: у отклонённого текста в поле text лежит шаблон,
            # поэтому «лишние числа» по нему считать нельзя — берём их из результата.
            "textSource": "template" if result.degraded else "model",
            "inventedNumbers": list(result.invented_numbers),
            "extraNumbers": (
                sorted(numbers_in_text(result.text) - numbers_in_payload(payload))
                if not result.degraded
                else []
            ),
            "text": result.text,
            "textLength": len(result.text),
            # Вход для модели: полный ответ против проекции — измеряем на каждой заявке.
            "payloadChars": len(json.dumps(payload, ensure_ascii=False)),
            "projectedChars": len(json.dumps(project_payload(payload), ensure_ascii=False)),
        }

    cases = fixture_cases(fixtures)
    served = [cases[index % len(cases)] for index in range(requests)]

    results = [await run_case(body, payloads, llm) for body, payloads in served]
    disabled = [await run_case(served[0][0], served[0][1], None)]

    model_texts = [row for row in results if not row["degraded"]]
    by_numbers = [row for row in results if row["reason"] == "numbers"]
    other = [row for row in results if row["degraded"] and row["reason"] != "numbers"]
    savings = sorted(
        round(100 - row["projectedChars"] * 100 / row["payloadChars"]) for row in results
    )
    ttfts = [row["ttftMs"] for row in results if row["ttftMs"] is not None]
    times = [row["elapsedMs"] for row in results if row["elapsedMs"] is not None]

    artifact: dict[str, Any] = {
        "date": date.today().isoformat(),
        "provider": env.get("LLM_BASE_URL"),
        "model": getattr(llm, "model", None) if llm is not None else None,
        "timeoutSeconds": parse_timeout(env.get("LLM_TIMEOUT")),
        "requests": len(results),
        "modelTexts": len(model_texts),
        "rejectedForNumbers": len(by_numbers),
        "otherDegraded": len(other),
        "modelTextsWithoutInventedNumbers": sum(1 for row in model_texts if not row["extraNumbers"]),
        "inventedSample": sorted({number for row in results for number in row["inventedNumbers"]})[:10],
        "ttftMs": {"p50": _percentile(ttfts, 0.5), "p95": _percentile(ttfts, 0.95)},
        "elapsedMs": {"p50": _percentile(times, 0.5), "p95": _percentile(times, 0.95)},
        "payloadProjection": {
            "fullChars": [row["payloadChars"] for row in results],
            "projectedChars": [row["projectedChars"] for row in results],
            "savingPercentP50": savings[len(savings) // 2] if savings else None,
            "savingPercentMin": savings[0] if savings else None,
            "savingPercentMax": savings[-1] if savings else None,
        },
        "toolsUsed": sorted({tool for row in results for tool in row["tools"]}),
        "results": results,
        "disabledModel": disabled,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return artifact


# START_CONTRACT: main
#   PURPOSE: Разобрать аргументы, прогнать приёмку и напечатать итог.
#   INPUTS: { argv: Sequence[str] | None - аргументы командной строки }
#   OUTPUTS: { int - код возврата }
#   SIDE_EFFECTS: [вызовы модели, запись артефакта, вывод в stderr]
# END_CONTRACT: main
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=20, help="сколько заявок прогнать")
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    artifact = asyncio.run(run_acceptance(args.requests, args.fixtures, args.output))
    print(
        f"{artifact['model']}: заявок {artifact['requests']}, текстов модели {artifact['modelTexts']}, "
        f"отклонено по числам {artifact['rejectedForNumbers']}, прочее {artifact['otherDegraded']}; "
        f"TTFT p50 {artifact['ttftMs']['p50']} мс, записано {args.output}",
        file=sys.stderr,
    )
    return 0 if artifact["modelTexts"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
