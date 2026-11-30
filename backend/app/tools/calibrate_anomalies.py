# START_MODULE_CONTRACT
#   PURPOSE: Откалибровать пороги аномалий на записанных ответах MCP: сколько заявок из двадцати
#     дают каждый вид аномалии и какие значения порогов при этом действуют.
#   SCOPE: Прогон проверок по фикстурам, подсчёт частоты по видам, запись артефакта.
#     Пороги живут в M-ANOMALY-DETECTOR и здесь не меняются.
#   DEPENDS: M-ANOMALY-DETECTOR, M-CHECK-SERVICE
#   LINKS: M-ANOMALY-DETECTOR, V-M-ANOMALY-DETECTOR
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   DEFAULT_OUTPUT - артефакт калибровки
#   DEFAULT_FIXTURES - каталог записанных ответов MCP
#   FIXTURE_DATE - дата снимков фикстур
#   calibrate - прогнать заявки и собрать частоту аномалий
#   main - CLI
# END_MODULE_MAP
"""Калибровка порогов аномалий на записанных данных.

Прогон детерминирован: числа берутся из записанных ответов MCP, сеть не нужна. Задача —
увидеть, какие пороги дают живой случай на демонстрации и при этом не срабатывают на каждой
заявке. Значения порогов меняются по замеру без ADR.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Sequence

from app.checks.anomalies import WINDOW_CANDLES
from app.checks.thresholds import Thresholds
from app.service.check_service import CheckService
from app.tools.bench_latency import FixtureClient, fixture_cases

DEFAULT_FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "artifacts" / "anomalies-c014.json"
FIXTURE_DATE = date(2026, 11, 17)


# START_CONTRACT: calibrate
#   PURPOSE: Прогнать заявки фикстур и посчитать, сколько раз срабатывает каждый вид аномалии.
#   INPUTS: { cases: Sequence[tuple[dict, dict]] - заявка и записанные ответы MCP }
#   OUTPUTS: { dict - артефакт с порогами, частотой по видам и разбором по заявкам }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: calibrate
async def calibrate(cases: Sequence[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    from app.api.schemas import CheckRequest

    rows: list[dict[str, Any]] = []
    counter: Counter[str] = Counter()
    for body, payloads in cases:
        service = CheckService(client=FixtureClient(payloads), today=FIXTURE_DATE)
        response = await service.check(CheckRequest(**body))
        anomalies = [anomaly.model_dump() for anomaly in response.anomalies]
        for anomaly in anomalies:
            counter[anomaly["kind"]] += 1
        rows.append(
            {
                "case": body["instrument"]["ticker"],
                "direction": body["direction"],
                "quantity": body["quantity"],
                "anomalies": [
                    {
                        "kind": anomaly["kind"],
                        "severity": anomaly["severity"],
                        "actual": anomaly["actual"],
                        "threshold": anomaly["threshold"],
                        "window": anomaly["window"],
                        "message": anomaly["message"],
                    }
                    for anomaly in anomalies
                ],
            }
        )

    with_any = sum(1 for row in rows if row["anomalies"])
    return {
        "date": FIXTURE_DATE.isoformat(),
        "cases": len(rows),
        "casesWithAnomalies": with_any,
        "shareWithAnomalies": round(with_any * 100 / len(rows)) if rows else 0,
        "byKind": dict(sorted(counter.items())),
        "thresholds": {
            "spreadMinBps": float(Thresholds().anomaly_spread_min_bps),
            "spreadSkewFactor": float(Thresholds().anomaly_spread_skew_factor),
            "priceMoveSigma": float(Thresholds().anomaly_price_move_sigma),
            "eventWindowDays": Thresholds().anomaly_event_window_days,
            "windowCandles": WINDOW_CANDLES,
        },
        "rows": rows,
    }


# START_CONTRACT: main
#   PURPOSE: Разобрать аргументы, прогнать калибровку и записать артефакт.
#   INPUTS: { argv: Sequence[str] | None }
#   OUTPUTS: { int - код возврата }
#   SIDE_EFFECTS: [запись артефакта, вывод в stderr]
# END_CONTRACT: main
def main(argv: Sequence[str] | None = None) -> int:
    import asyncio

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    artifact = asyncio.run(calibrate(fixture_cases(args.fixtures)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"заявок {artifact['cases']}: с аномалиями {artifact['casesWithAnomalies']} "
        f"({artifact['shareWithAnomalies']}%), по видам {artifact['byKind']}; записано {args.output}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
