"""T-010: оркестрация /check — квалификация, fan-out, сборка ответа."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Mapping

import pytest

from app.api.schemas import CheckRequest
from app.service.check_service import CheckService
from app.service.errors import (
    InstrumentMissing,
    McpDown,
    QualificationRestricted,
    UnsupportedClass,
)


def q(units: str, nano: int = 0) -> dict[str, str | int]:
    return {"units": units, "nano": nano}


def request_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "accountId": "acc-1",
        "instrument": {"ticker": "SBER", "classCode": "TQBR"},
        "direction": "buy",
        "quantity": 100,
        "orderType": "limit",
        "price": "300.15",
        "depth": 50,
        "horizonMinutes": 5,
    }
    payload.update(overrides)
    return payload


class FakeClient:
    def __init__(self, handlers: Mapping[str, Any], fail: frozenset[str] = frozenset()) -> None:
        self.handlers = handlers
        self.fail = fail
        self.calls: list[str] = []

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None) -> Any:
        from app.mcp.client import ToolResult

        payload = dict(arguments or {})
        self.calls.append(name)
        if name in self.fail:
            from app.mcp.client import MCPUnavailable

            raise MCPUnavailable(f"MCP недоступен при вызове {name}")
        handler = self.handlers.get(name, {})
        data = handler(payload) if callable(handler) else handler
        return ToolResult(tool=name, data=data, cached=False, at="2026-11-17T09:30:00+00:00")


def handlers(**overrides: Any) -> dict[str, Any]:
    def candles(arguments: Mapping[str, Any]) -> dict[str, Any]:
        if arguments.get("interval") == "day":
            return {
                "candles": [
                    {"time": "2026-11-13T00:00:00Z", "open": q("98"), "high": q("102"), "low": q("97"), "close": q("100"), "volume": q("1000")},
                    {"time": "2026-11-14T00:00:00Z", "open": q("100"), "high": q("112"), "low": q("99"), "close": q("110"), "volume": q("2000")},
                    {"time": "2026-11-17T00:00:00Z", "open": q("110"), "high": q("111"), "low": q("98"), "close": q("99"), "volume": q("3000")},
                ]
            }
        return {
            "candles": [
                {
                    "time": f"2026-11-17T09:{minute:02d}:00Z",
                    "open": q("300"),
                    "high": q("301"),
                    "low": q("299"),
                    "close": q("300"),
                    "volume": q("100"),
                }
                for minute in range(10)
            ]
        }

    base = {
        "invest_get_user_info": {"qualStatus": "QUAL_STATUS_QUALIFIED", "qualifiedForWorkWith": ["share", "bond"]},
        "invest_get_share": {
            "ticker": "SBER",
            "classCode": "TQBR",
            "instrumentUid": "uid-1",
            "lot": 10,
            "minPriceIncrement": {"units": "0", "nano": 10_000_000},
            "currency": "rub",
            "apiTradeAvailableFlag": True,
            "instrumentKind": "INSTRUMENT_TYPE_SHARE",
        },
        "invest_get_orderbook": {
            "bids": [{"price": q("300", 50_000_000), "quantity": q("200")}],
            "asks": [{"price": q("300", 150_000_000), "quantity": q("200")}],
            "limitUp": q("324", 100_000_000),
            "limitDown": q("276", 200_000_000),
            "orderbookTs": "2026-11-17T09:30:00Z",
        },
        "invest_get_candles": candles,
        "invest_get_trading_statuses": {
            "tradingStatus": "SECURITY_TRADING_STATUS_NORMAL_TRADING",
            "limitOrderAvailableFlag": True,
            "marketOrderAvailableFlag": True,
            "bestpriceOrderAvailableFlag": True,
        },
        "invest_get_portfolio": {
            "accountId": "acc-1",
            "totalAmountShares": q("3001"),
            "totalAmountBonds": q("0"),
            "totalAmountCurrencies": q("5000"),
            "positions": [
                {
                    "instrumentUid": "uid-1",
                    "ticker": "SBER",
                    "classCode": "TQBR",
                    "quantity": q("50"),
                    "currentPrice": q("300", 100_000_000),
                    "instrumentType": "share",
                }
            ],
        },
        "invest_get_broker_account_margin": {
            "liquidPortfolio": q("100000"),
            "startingMargin": q("25000"),
            "minimalMargin": q("12000"),
            "fundsSufficiencyLevel": q("4"),
            "amountOfMissingFunds": q("0"),
        },
        "invest_get_risk_rates": {
            "rates": [
                {"riskLevelCode": "1", "longRiskRate": q("0", 200_000_000), "shortRiskRate": q("0", 250_000_000), "maxLots": 100}
            ]
        },
        "invest_get_order_price": {"commission": q("0", 450_000_000)},
        "invest_get_asset": {"asset": {"ticker": "SBER"}},
        "invest_get_brand": {"brand": {"sector": "financial"}},
        "invest_get_dividends": {"dividends": []},
        "invest_get_bond_events": {"events": []},
    }
    base.update(overrides)
    return base


def make_service(client: FakeClient) -> CheckService:
    return CheckService(
        client=client,
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: __import__("uuid").UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )


async def test_happy_path_returns_full_contract() -> None:
    client = FakeClient(handlers())

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))

    assert response.contract_version == 1
    assert str(response.request_id) == "7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"
    assert [flag.id for flag in response.flags] == ["slippage", "concentration", "margin", "costs", "eligibility"]
    assert response.alternative is not None
    assert response.execution.is_.total_bps > 0
    assert response.execution.as_is.coverage == 1
    assert any("верхняя граница" in warning for warning in response.warnings)
    assert len(response.sources) == len(client.calls)


async def test_profile_is_queried_first() -> None:
    client = FakeClient(handlers())

    await make_service(client).check(CheckRequest.model_validate(request_payload()))

    assert client.calls[0] == "invest_get_user_info"


async def test_restricted_client_stops_before_market_data() -> None:
    payloads = handlers()
    payloads["invest_get_user_info"] = {"qualStatus": "QUAL_STATUS_QUALIFIED", "qualifiedForWorkWith": ["bond"]}
    client = FakeClient(payloads)

    with pytest.raises(QualificationRestricted) as error:
        await make_service(client).check(CheckRequest.model_validate(request_payload()))

    assert "invest_get_orderbook" not in client.calls
    assert "invest_get_candles" not in client.calls
    assert "invest_get_portfolio" not in client.calls
    assert "300.15" not in str(error.value)
    assert error.value.status == 403


async def test_missing_candles_degrade_to_warning_not_error() -> None:
    client = FakeClient(handlers(), fail=frozenset({"invest_get_candles"}))

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))

    assert response.alternative is None
    assert any("Альтернатива не построена" in warning for warning in response.warnings)
    assert any("Нет минутных свечей" in warning for warning in response.warnings)


async def test_mcp_failure_maps_to_unavailable() -> None:
    client = FakeClient(handlers(), fail=frozenset({"invest_get_portfolio"}))

    with pytest.raises(McpDown):
        await make_service(client).check(CheckRequest.model_validate(request_payload()))


async def test_point_currency_maps_to_unsupported_class() -> None:
    payloads = handlers()
    payloads["invest_get_share"] = {**payloads["invest_get_share"], "currency": "pt"}
    client = FakeClient(payloads)

    with pytest.raises(UnsupportedClass):
        await make_service(client).check(CheckRequest.model_validate(request_payload()))


async def test_missing_instrument_is_not_found() -> None:
    payloads = handlers()
    payloads["invest_get_share"] = {}
    payloads["invest_get_bond"] = {}
    client = FakeClient(payloads)

    with pytest.raises(InstrumentMissing):
        await make_service(client).check(CheckRequest.model_validate(request_payload()))


async def test_margin_without_rate_is_marked_info() -> None:
    client = FakeClient(handlers(invest_get_risk_rates={"rates": []}))

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    margin = next(flag for flag in response.flags if flag.id == "margin")

    assert margin.severity == "info"
    assert margin.estimated is True
    assert "риск-ставка" in margin.message


async def test_unqualified_status_and_missing_profile_stop_before_market() -> None:
    for profile in (
        {"qualStatus": "QUAL_STATUS_UNQUALIFIED", "qualifiedForWorkWith": ["share"]},
        {},
    ):
        payloads = handlers()
        payloads["invest_get_user_info"] = profile
        client = FakeClient(payloads)

        with pytest.raises(QualificationRestricted):
            await make_service(client).check(CheckRequest.model_validate(request_payload()))

        assert "invest_get_orderbook" not in client.calls
        assert "invest_get_portfolio" not in client.calls


async def test_limit_below_ask_reports_no_fill_instead_of_full_execution() -> None:
    client = FakeClient(handlers())

    response = await make_service(client).check(
        CheckRequest.model_validate(request_payload(price="300.10"))
    )

    assert response.execution.as_is.filled_lots == 0
    assert response.execution.as_is.coverage == 0
    assert response.execution.as_is.vwap == "300.1"
    assert response.execution.is_.total_bps == 0
    assert any("Немедленного исполнения нет" in warning for warning in response.warnings)


async def test_limit_caps_partial_fill_and_keeps_remainder_in_order() -> None:
    client = FakeClient(handlers())

    response = await make_service(client).check(
        CheckRequest.model_validate(request_payload(price="300.15", quantity=300))
    )

    assert response.execution.as_is.filled_lots == 200
    assert float(response.execution.as_is.coverage) == pytest.approx(2 / 3, abs=1e-4)
    assert response.execution.as_is.estimated is True
    assert any("исполняется частично" in warning for warning in response.warnings)
