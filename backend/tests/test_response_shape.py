"""C-032: машинночитаемые последствия заявки — сумма, статус исполнения, остаток.

Проверки не выдумывают числа: ожидаемая сумма выводится из самого ответа
(`filledLots × lotSize × vwap + is.totalRub`), статус — из `coverage`, типа заявки и
количества. Живой эталон читается из артефакта, записанного в торговую сессию.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.api.schemas import CheckRequest
from fakes.mcp import FakeClient, handlers, request_payload
from test_service import make_service

ARTIFACT = Path(__file__).resolve().parents[1] / "artifacts" / "response-shape-c032.json"


def order_value(response) -> Decimal:
    execution = response.model_dump(by_alias=True, mode="json")["execution"]
    filled = Decimal(int(execution["asIs"]["filledLots"]))
    return filled * Decimal(str(response.instrument.lot_size)) * Decimal(execution["asIs"]["vwap"])


async def check_with(payload: dict) -> object:
    client = FakeClient(handlers())
    return await make_service(client).check(CheckRequest.model_validate(payload))


def execution_of(response) -> dict:
    return response.model_dump(by_alias=True, mode="json")["execution"]


async def test_order_value_is_filled_notional_plus_costs() -> None:
    """Сумма к списанию = исполненная часть по средней цене плюс полные издержки."""
    response = await check_with(request_payload())

    execution = execution_of(response)
    expected = order_value(response) + Decimal(execution["is"]["totalRub"])

    assert Decimal(execution["orderValueRub"]).quantize(Decimal("0.01")) == expected.quantize(Decimal("0.01"))
    assert execution["orderValueEstimated"] is False, "лимитная заявка с фиксированной ценой — не оценка"


async def test_market_order_value_is_marked_estimated() -> None:
    """У рыночной заявки цены нет — сумма честно помечается оценкой."""
    response = await check_with(request_payload(orderType="market", price=None))

    assert execution_of(response)["orderValueEstimated"] is True


async def test_full_fill_status_and_remainder() -> None:
    response = await check_with(request_payload())
    execution = execution_of(response)

    assert execution["asIs"]["status"] == "full"
    assert execution["asIs"]["remainingLots"] == 0


async def test_limit_remainder_queues() -> None:
    """У лимитной заявки неисполненный остаток встаёт в очередь."""
    response = await check_with(request_payload(quantity=500))
    execution = execution_of(response)

    assert execution["asIs"]["status"] == "queued"
    assert execution["asIs"]["remainingLots"] == int(500 - execution["asIs"]["filledLots"]) > 0


async def test_market_remainder_is_partial() -> None:
    """У рыночной заявки неисполненный остаток не исполняется, а не висит в очереди."""
    response = await check_with(request_payload(quantity=500, orderType="market", price=None))
    execution = execution_of(response)

    assert execution["asIs"]["status"] == "partial"
    assert execution["asIs"]["remainingLots"] > 0


async def test_limit_below_the_book_does_not_fill() -> None:
    """Лимитная цена ниже лучшего предложения — заявка не исполняется вовсе."""
    response = await check_with(request_payload(price="300.00"))
    execution = execution_of(response)

    assert execution["asIs"]["filledLots"] == 0
    assert execution["asIs"]["status"] == "none"
    assert execution["asIs"]["remainingLots"] == int(request_payload()["quantity"])


@pytest.mark.skipif(
    not ARTIFACT.exists(),
    reason="живой эталон C-032 записывается в торговую сессию (backend/app/tools/record_response_shape.py)",
)
def test_live_reference_matches_computed_values() -> None:
    """Живой ответ брокера — эталон: сумма и статус пересчитываются из его же чисел."""
    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    responses = [item for item in data["responses"] if "response" in item]
    if not responses:
        # Артефакт может содержать только отказы: запись сделана вне торговой сессии.
        # Это честный живой результат, но эталоном он не является — ждём окно сессии.
        pytest.skip("в артефакте только отказы: запись сделана вне торговой сессии")

    for item in responses:
        body = item["response"]
        execution = body["execution"]
        as_is = execution["asIs"]
        expected = (
            Decimal(int(as_is["filledLots"]))
            * Decimal(str(body["instrument"]["lotSize"]))
            * Decimal(as_is["vwap"])
            + Decimal(execution["is"]["totalRub"])
        ).quantize(Decimal("0.01"))
        assert Decimal(execution["orderValueRub"]).quantize(Decimal("0.01")) == expected, item["label"]
        assert as_is["remainingLots"] == max(
            int(body["order"]["quantity"]) - int(as_is["filledLots"]), 0
        ), item["label"]


async def test_thresholds_match_the_checks_configuration() -> None:
    """Пороги в ответе — те же, что применяют проверки, а не литералы интерфейса."""
    from app.checks.thresholds import Thresholds

    response = await check_with(request_payload())
    view = response.thresholds
    defaults = Thresholds()

    assert view.share_warning == float(defaults.share_warning)
    assert view.share_info == float(defaults.share_info)
    assert view.sector_warning == float(defaults.sector_warning)
    assert view.sector_info == float(defaults.sector_info)
    assert view.margin_warning == float(defaults.margin_warning)
    assert view.margin_info == float(defaults.margin_info)
    assert view.slippage_info == float(defaults.slippage_info)
    assert view.slippage_warning == float(defaults.slippage_warning)
    assert view.costs_info == float(defaults.costs_info)
    assert view.costs_warning == float(defaults.costs_warning)
    assert view.event_horizon_days == defaults.event_horizon_days


async def test_thresholds_reflect_environment_override() -> None:
    """Переопределение порога меняет и проверку, и ответ: литералов в ответе нет."""
    from decimal import Decimal

    from app.checks.thresholds import Thresholds
    from test_service import make_service as build_service

    custom = Thresholds(share_warning=Decimal("40"), costs_warning=Decimal("15"))
    client = FakeClient(handlers())
    service = build_service(client)
    service.thresholds = custom

    response = await service.check(CheckRequest.model_validate(request_payload()))

    assert response.thresholds.share_warning == 40.0
    assert response.thresholds.costs_warning == 15.0
