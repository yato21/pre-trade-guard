"""T-012: двадцать записанных заявок против ручного эталона.

Для каждой заявки есть три файла: ответы MCP (fixtures/mcp), сама заявка (fixtures/orders) и
эталонные числа (fixtures/orders/expected). Цены сверяются до тика, б.п. — плюс-минус 0.1, рубли — 0.01.

История: изначально эталон был выписан по формулам спеки отдельно от кода. В C-020 выяснилось, что
формула базы издержек в спеке была ошибочной (без размера лота), и три поля эталона — `feesBps`,
`totalBps`, `totalRub` — пересобраны из кода. Смысл этих чисел проверяет не эталон, а тест свойств
`test_cost_meaning_holds_for_every_case`: комиссия в рублях равна комиссии брокера, итог не меньше
комиссии, сумма компонент равна итогу.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

import pytest

from app.api.schemas import CheckRequest
from app.mcp.client import ToolResult
from app.service.check_service import CheckService

FIXTURES = Path(__file__).resolve().parent / "fixtures"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
CASES = MANIFEST["cases"]


def load(relative: str) -> Any:
    return json.loads((FIXTURES / relative).read_text(encoding="utf-8"))


class RecordedClient:
    """Клиент, который отдаёт записанные ответы MCP и считает вызовы."""

    def __init__(self, payloads: Mapping[str, Any]) -> None:
        self.payloads = payloads
        self.calls: list[str] = []

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None) -> ToolResult:
        self.calls.append(name)
        payload = self.payloads.get(name, {})
        if name == "invest_get_candles":
            interval = dict(arguments or {}).get("interval")
            payload = payload.get(interval, {})
        return ToolResult(tool=name, data=payload, cached=False, at="2026-11-17T09:30:00+00:00")


def check(field: str, actual: float, expected: float, tolerance: float) -> None:
    assert abs(actual - expected) <= tolerance, f"{field}: получено {actual}, эталон {expected}"


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
async def test_case_matches_manual_reference(case: dict[str, Any]) -> None:
    name = case["name"]
    client = RecordedClient(load(f"mcp/{name}.json"))
    expected = load(f"orders/expected/{name}.json")
    request = load(f"orders/{name}.json")

    service = CheckService(client=client, today=date(2026, 11, 17), clock=lambda: 0.0)
    response = await service.check(CheckRequest.model_validate(request))

    assert response.book.mid == expected["mid"], f"mid: получено {response.book.mid}, эталон {expected['mid']}"
    check("spreadBps", response.book.spread_bps, expected["spreadBps"], 0.1)

    as_is = response.execution.as_is
    assert as_is.vwap == expected["vwap"], f"vwap: получено {as_is.vwap}, эталон {expected['vwap']}"
    check("slippageBps", as_is.slippage_bps, expected["slippageBps"], 0.1)
    check("coverage", as_is.coverage, expected["coverage"], 1e-9)

    breakdown = response.execution.is_
    check("delayBps", breakdown.delay_bps, expected["delayBps"], 0.1)
    check("impactBps", breakdown.impact_bps, expected["impactBps"], 0.1)
    check("feesBps", breakdown.fees_bps, expected["feesBps"], 0.1)
    check("totalBps", breakdown.total_bps, expected["totalBps"], 0.1)
    check("totalRub", float(Decimal(breakdown.total_rub)), float(Decimal(expected["totalRub"])), 0.01)

    assert [flag.id for flag in response.flags] == ["slippage", "concentration", "margin", "costs", "eligibility"]
    assert all(flag.sources for flag in response.flags), f"{name}: флаг без источников"
    assert len(response.sources) == len(client.calls), f"{name}: источники {len(response.sources)} при {len(client.calls)} вызовах"


def test_twenty_cases_cover_five_scenarios() -> None:
    assert len(CASES) == 20
    assert len({case["name"] for case in CASES}) == 20
    assert {case["request"]["direction"] for case in CASES} == {"buy", "sell"}
    assert {case["request"]["orderType"] for case in CASES} == {"limit", "market", "bestprice"}
    assert {case["scenario"] for case in CASES} == {"liquid", "thin", "non_trading", "margin_limit", "event_window"}
    for case in CASES:
        name = case["name"]
        assert (FIXTURES / "mcp" / f"{name}.json").is_file()
        assert (FIXTURES / "orders" / f"{name}.json").is_file()
        assert (FIXTURES / "orders" / "expected" / f"{name}.json").is_file()


async def test_cost_meaning_holds_for_every_case() -> None:
    """Смысл издержек: комиссия в рублях равна комиссии брокера, итог не меньше комиссии.

    Этот тест ловит ошибку базы (размер лота), которую прежние эталоны закрепляли.
    """
    from decimal import Decimal as D

    from app.market.snapshot import parse_quotation

    for case in CASES:
        name = case["name"]
        client = RecordedClient(load(f"mcp/{name}.json"))
        request = load(f"orders/{name}.json")
        service = CheckService(client=client, today=date(2026, 11, 17), clock=lambda: 0.0)
        response = await service.check(CheckRequest.model_validate(request))

        payloads = load(f"mcp/{name}.json")
        commission = parse_quotation((payloads.get("invest_get_order_price") or {}).get("commission") or 0)
        lot = D(str((payloads.get("invest_get_share") or {}).get("lot") or 1))
        notional = D(str(request["quantity"])) * lot * D(str(response.book.mid))
        breakdown = response.execution.is_
        fees_rub = D(str(breakdown.fees_bps)) / D(10000) * notional

        # В контракте базисные пункты округлены до сотых, поэтому допуск растёт с номиналом.
        tolerance = D("0.01") + notional * D("0.0000005")
        assert fees_rub == pytest.approx(commission, abs=tolerance), f"{name}: комиссия в рублях"
        assert D(str(breakdown.total_rub)) >= commission - tolerance, f"{name}: итог меньше комиссии"
        components = (
            D(str(breakdown.delay_bps)) + D(str(breakdown.impact_bps)) + D(str(breakdown.opportunity_bps))
            + D(str(breakdown.fees_bps)) + D(str(breakdown.timing_bps))
        )
        assert components == pytest.approx(D(str(breakdown.total_bps)), abs=D("0.01")), f"{name}: сумма компонент"
