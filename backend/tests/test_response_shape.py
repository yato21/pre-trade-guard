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


async def test_order_value_is_the_order_notional() -> None:
    """Сумма заявки — её номинал по фиксированной цене, без накрутки издержек.

    Задержка и влияние уже сидят в средней цене исполнения, а стоимость неисполненной части —
    не списание, поэтому складывать номинал с полными издержками нельзя (нашло ревью C-032).
    """
    payload = request_payload()
    response = await check_with(payload)

    execution = execution_of(response)
    expected = (
        Decimal(int(payload["quantity"])) * Decimal(str(response.instrument.lot_size)) * Decimal(payload["price"])
    )

    assert Decimal(execution["orderValueRub"]).quantize(Decimal("0.01")) == expected.quantize(Decimal("0.01"))
    assert execution["orderValueEstimated"] is False, "лимитная заявка с фиксированной ценой — не оценка"


async def test_order_value_matches_derived_narrative_number() -> None:
    """То же число, что код готовит для текста модели: в одном пайплайне не может быть двух сумм."""
    from app.llm.orchestrator import derived_numbers

    response = await check_with(request_payload())
    derived = derived_numbers(response.model_dump(by_alias=True, mode="json"))

    assert Decimal(derived["orderValueRub"]) == Decimal(execution_of(response)["orderValueRub"])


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


async def test_limit_below_the_book_rests_in_queue() -> None:
    """Лимитная цена ниже лучшего предложения: исполнения нет, но остаток встаёт в очередь.

    «Не исполнена» — это про рыночную заявку без объёма, а лимит вне рынка ждёт в книге.
    """
    payload = request_payload(price="300.00")
    response = await check_with(payload)
    execution = execution_of(response)

    assert execution["asIs"]["filledLots"] == 0
    assert execution["asIs"]["status"] == "queued"
    assert execution["asIs"]["remainingLots"] == int(payload["quantity"])


@pytest.mark.skipif(
    not ARTIFACT.exists(),
    reason="живой эталон C-032 записывается в торговую сессию (python3 -m app.tools.record_response_shape)",
)
def test_live_reference_matches_computed_values() -> None:
    """Живой ответ брокера — эталон: сумма, статус, остаток, пороги и дельта сходятся с его же числами."""
    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    records = data["responses"]
    responses = [item for item in records if "response" in item]
    if not responses:
        # Запись вне торговой сессии даёт только отказы: это честный результат, но не эталон.
        pytest.skip("в артефакте только отказы: запись сделана вне торговой сессии")

    labels = {item["label"] for item in responses}
    assert len(labels) == len(responses), "дубли записей в артефакте"
    for paper in ("SBER/TQBR", "TMOS@/SPBRU", "SU26238RMFS4/TQOB", "RU000A109X37/TQCB"):
        assert any(label.startswith(paper) for label in labels), f"нет записи по {paper}"

    statuses: set[str] = set()
    for item in responses:
        body = item["response"]
        execution = body["execution"]
        as_is = execution["asIs"]
        status = as_is["status"]
        statuses.add(status)

        # Сумма заявки: номинал по цене заявки (лимит) или по средней цене (рынок).
        price = body["order"].get("price")
        notional_price = Decimal(price) if price is not None else Decimal(as_is["vwap"])
        expected = (
            Decimal(int(body["order"]["quantity"]))
            * Decimal(str(body["instrument"]["lotSize"]))
            * notional_price
        ).quantize(Decimal("0.01"))
        assert Decimal(execution["orderValueRub"]).quantize(Decimal("0.01")) == expected, item["label"]
        assert execution["orderValueEstimated"] == (price is None), item["label"]

        # Статус не противоречит данным: остаток есть — не «полностью»; лимит с остатком — очередь.
        remaining = int(as_is["remainingLots"])
        assert remaining == max(int(body["order"]["quantity"]) - int(as_is["filledLots"]), 0), item["label"]
        if remaining == 0:
            assert status == "full", item["label"]
        elif body["order"]["orderType"] == "limit":
            assert status == "queued", item["label"]
        else:
            assert status in {"partial", "none"}, item["label"]

        # Пороги приходят объектом и не пусты; дельта пересчитывается из полей.
        assert body["thresholds"]["shareWarning"] > 0, item["label"]
        assert body["thresholds"]["eventHorizonDays"] >= 0, item["label"]
        if body.get("alternative"):
            assert body["alternative"]["deltaVsAsIsBps"] == pytest.approx(
                body["alternative"]["expectedCostBps"]
                + execution["is"]["feesBps"]
                - execution["is"]["totalBps"],
                abs=0.01,
            ), item["label"]

    assert "full" in statuses, "в эталоне нет полного исполнения"
    assert statuses & {"partial", "queued", "none"}, "в эталоне нет неполного исполнения"


async def test_thresholds_are_the_same_object_the_checks_use() -> None:
    """Пороги в ответе — тот же Thresholds, что применяет расчёт, а не литералы интерфейса."""
    from app.checks.thresholds import Thresholds

    explicit = Thresholds()
    client = FakeClient(handlers())
    service = make_service(client)
    service.thresholds = explicit

    response = await service.check(CheckRequest.model_validate(request_payload()))
    view = response.thresholds

    assert view.share_warning == float(explicit.share_warning)
    assert view.share_info == float(explicit.share_info)
    assert view.sector_warning == float(explicit.sector_warning)
    assert view.sector_info == float(explicit.sector_info)
    assert view.margin_warning == float(explicit.margin_warning)
    assert view.margin_info == float(explicit.margin_info)
    assert view.slippage_info == float(explicit.slippage_info)
    assert view.slippage_warning == float(explicit.slippage_warning)
    assert view.costs_info == float(explicit.costs_info)
    assert view.costs_warning == float(explicit.costs_warning)
    assert view.event_horizon_days == explicit.event_horizon_days


async def test_thresholds_reflect_custom_values() -> None:
    """Другой набор порогов меняет и проверку, и ответ: литералов в ответе нет."""
    from decimal import Decimal

    from app.checks.thresholds import Thresholds

    custom = Thresholds(share_warning=Decimal("40"), costs_warning=Decimal("15"))
    client = FakeClient(handlers())
    service = make_service(client)
    service.thresholds = custom

    response = await service.check(CheckRequest.model_validate(request_payload()))
    concentration = next(flag for flag in response.flags if flag.id == "concentration")

    assert response.thresholds.share_warning == 40.0
    assert response.thresholds.costs_warning == 15.0
    # Тот же порог применяет проверка: доля 41% при пороге 40% даёт предупреждение.
    assert concentration.severity == "warning"
