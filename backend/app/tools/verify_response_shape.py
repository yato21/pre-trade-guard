# START_MODULE_CONTRACT
#   PURPOSE: Проверить полноту и согласованность живого эталона формы ответа C-032.
#   SCOPE: Артефакт backend/artifacts/response-shape-c032.json; одни и те же правила для теста и для записи.
#   DEPENDS: M-CHECK-API
#   LINKS: C-032, C-034, V-M-CHECK-SERVICE
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   validate - вернуть список нарушений эталона (пусто — эталон пригоден)
#   main - проверить эталон из командной строки и упасть при нарушениях
#   ARTIFACT - константа эталона формы ответа
#   PAPERS - константа эталона формы ответа
#   SCENARIOS - константа эталона формы ответа
#   MIN_RECORDS - константа эталона формы ответа
#   TOLERANCE - константа эталона формы ответа
# END_MODULE_MAP
"""Проверка живого эталона формы ответа.

Один источник правил: тест `test_live_reference_matches_computed_values` и запись
`record_response_shape` должны соглашаться в том, что считать полноценным эталоном.
Неполный артефакт (отказы, меньше двенадцати записей, отсутствие сценария, чужая бумага
в метке, расхождение суммы, статуса, остатка, порогов или дельты) — нарушение.

    python3 -m app.tools.verify_response_shape
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT

ARTIFACT = REPO_ROOT / "backend" / "artifacts" / "response-shape-c032.json"
PAPERS = ("SBER/TQBR", "TMOS@/SPBRU", "SU26238RMFS4/TQOB", "RU000A109X37/TQCB")
SCENARIOS = ("market_full", "market_deep", "limit_queue", "limit_crossing")
MIN_RECORDS = 12
TOLERANCE = Decimal("0.01")


def validate(records: list[dict[str, Any]]) -> list[str]:
    """Вернуть нарушения эталона: пустой список означает, что эталон пригоден."""
    problems: list[str] = []
    refused = [item["label"] for item in records if "response" not in item]
    if refused:
        problems.append(f"в артефакте есть отказы: {refused[:4]}")
    if len(records) < MIN_RECORDS:
        problems.append(f"в артефакте {len(records)} записей, нужно не меньше {MIN_RECORDS}")

    labels = {item["label"] for item in records}
    if len(labels) != len(records):
        problems.append("в артефакте повторяются метки")
    for paper in PAPERS:
        for scenario in SCENARIOS:
            if f"{paper} {scenario}" not in labels:
                problems.append(f"нет записи {paper} {scenario}")

    statuses: set[str] = set()
    for item in records:
        body = item.get("response")
        if body is None:
            continue
        label = item["label"]
        instrument = body["instrument"]
        if not label.startswith(f"{instrument['ticker']}/{instrument['classCode']}"):
            problems.append(f"метка не совпадает с бумагой в ответе: {label}")
        execution = body["execution"]
        as_is = execution["asIs"]
        status = as_is["status"]
        statuses.add(status)

        price = body["order"].get("price")
        notional_price = Decimal(price) if price is not None else Decimal(as_is["vwap"])
        expected = (
            Decimal(int(body["order"]["quantity"]))
            * Decimal(str(instrument["lotSize"]))
            * notional_price
        ).quantize(TOLERANCE)
        if Decimal(execution["orderValueRub"]).quantize(TOLERANCE) != expected:
            problems.append(f"сумма заявки расходится: {label}")
        if execution["orderValueEstimated"] != (price is None):
            problems.append(f"признак оценки расходится: {label}")

        remaining = int(as_is["remainingLots"])
        if remaining != max(int(body["order"]["quantity"]) - int(as_is["filledLots"]), 0):
            problems.append(f"остаток расходится: {label}")
        expected_status = (
            "full"
            if remaining == 0
            else ("queued" if body["order"]["orderType"] == "limit" else "partial")
        )
        if status != expected_status:
            problems.append(f"статус {status} не соответствует данным: {label}")

        problems.extend(_threshold_problems(label, body["thresholds"]))
        alternative = body.get("alternative")
        if alternative:
            problems.extend(_alternative_problems(label, alternative, execution, as_is))

    if "full" not in statuses:
        problems.append("в эталоне нет полного исполнения")
    if not statuses & {"partial", "queued"}:
        problems.append("в эталоне нет неполного исполнения")
    return problems


def _threshold_problems(label: str, thresholds: dict[str, Any]) -> list[str]:
    """Пороги: все поля пришли, положительны и упорядочены по смыслу severity."""
    problems: list[str] = []
    fields = {
        "shareInfo": "доля",
        "shareWarning": "доля",
        "sectorInfo": "сектор",
        "sectorWarning": "сектор",
        "marginWarning": "маржа",
        "marginInfo": "маржа",
        "slippageInfo": "проскальзывание",
        "slippageWarning": "проскальзывание",
        "costsInfo": "издержки",
        "costsWarning": "издержки",
    }
    for field in fields:
        if Decimal(str(thresholds.get(field, 0))) <= 0:
            problems.append(f"порог {field} не пришёл: {label}")
    if int(thresholds.get("eventHorizonDays", 0)) <= 0:
        problems.append(f"горизонт событий не пришёл: {label}")
    for info, warning in (
        ("shareInfo", "shareWarning"),
        ("sectorInfo", "sectorWarning"),
        ("slippageInfo", "slippageWarning"),
        ("costsInfo", "costsWarning"),
    ):
        if Decimal(str(thresholds[info])) >= Decimal(str(thresholds[warning])):
            problems.append(f"пороги {info}/{warning} перепутаны: {label}")
    # Достаточность маржи растёт вверх: предупреждение ниже внимания.
    if Decimal(str(thresholds["marginWarning"])) >= Decimal(str(thresholds["marginInfo"])):
        problems.append(f"пороги marginWarning/marginInfo перепутаны: {label}")
    return problems


def _alternative_problems(
    label: str,
    alternative: dict[str, Any],
    execution: dict[str, Any],
    as_is: dict[str, Any],
) -> list[str]:
    """Альтернатива: состав полей и дельта к текущему исполнению, когда исполнение состоялось."""
    problems: list[str] = []
    required = ("expectedCostBps", "queueAheadLots", "volumeToPriceLots")
    missing = [field for field in required if alternative.get(field) is None]
    problems.extend(f"альтернатива без {field}: {label}" for field in missing)
    if "expectedCostBps" in missing:
        return problems
    filled = int(as_is["filledLots"])
    if filled == 0:
        # Решение C-034 T-003: несостоявшуюся сделку с альтернативой не сравниваем.
        if alternative.get("deltaVsAsIsBps") not in (None, 0):
            problems.append(f"дельта при нулевом исполнении: {label}")
        return problems
    delta = alternative.get("deltaVsAsIsBps")
    if delta is None:
        problems.append(f"дельта не пришла при исполнении: {label}")
        return problems
    expected_delta = (
        Decimal(str(alternative["expectedCostBps"]))
        + Decimal(str(execution["is"]["feesBps"]))
        - Decimal(str(execution["is"]["totalBps"]))
    )
    if abs(Decimal(str(delta)) - expected_delta) > TOLERANCE:
        problems.append(f"дельта расходится: {label}")
    return problems


def main() -> int:
    if not ARTIFACT.exists():
        print(f"эталон не записан: {ARTIFACT}")
        return 1
    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    problems = validate(data.get("responses") or [])
    if problems:
        for problem in problems:
            print(f"- {problem}")
        return 1
    print(f"эталон пригоден: {len(data['responses'])} записей")
    return 0


if __name__ == "__main__":
    sys.exit(main())
