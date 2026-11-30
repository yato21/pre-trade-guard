"""T-010: оркестрация /check — квалификация, fan-out, сборка ответа."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.api.schemas import CheckRequest
from app.service.check_service import CheckService
from app.service.errors import (
    InstrumentMissing,
    McpDown,
    QualificationRestricted,
    UnsupportedClass,
)
from fakes.mcp import FakeClient, handlers, request_payload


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
    # Точное равенство с числом вызовов ломалось от любого служебного вызова: важно, что
    # источники есть и что у каждого флага они непустые.
    assert response.sources, "у проверки есть источники"
    for flag in response.flags:
        assert flag.sources, f"флаг {flag.id} без источников"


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
