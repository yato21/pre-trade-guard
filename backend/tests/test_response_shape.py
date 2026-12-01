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



async def test_order_value_covers_partial_and_zero_fill_paths() -> None:
    """Номинал не зависит от исполнения: лимит частичный и нулевой считаются по своей цене."""
    for quantity, price in ((500, "300.15"), (100, "300.00")):
        response = await check_with(request_payload(quantity=quantity, price=price))
        execution = execution_of(response)
        expected = (
            Decimal(quantity) * Decimal(str(response.instrument.lot_size)) * Decimal(price)
        )
        assert Decimal(execution["orderValueRub"]) == expected, (quantity, price)
        assert execution["orderValueEstimated"] is False, "лимит с ценой — не оценка"


async def test_sell_order_value_is_the_notional() -> None:
    """Продажа: сумма — тот же номинал, знак сделки на сумму не влияет."""
    payload = request_payload(direction="sell", price="300.00", quantity=100)
    response = await check_with(payload)
    execution = execution_of(response)
    expected = Decimal(100) * Decimal(str(response.instrument.lot_size)) * Decimal("300.00")

    assert Decimal(execution["orderValueRub"]) == expected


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
    reason="живой эталон C-032 ещё не записан (python3 -m app.tools.record_response_shape)",
)
def test_live_reference_matches_computed_values() -> None:
    """Живой ответ брокера — эталон и гейт полноты: правила одни с инструментом записи.

    Неполный артефакт не пропускается (отказы, меньше двенадцати записей, отсутствие
    сценария или расхождение величин — падение). Пропуск только когда артефакта нет вовсе.
    """
    from app.tools.verify_response_shape import validate

    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    problems = validate(data.get("responses") or [])

    assert not problems, "; ".join(problems[:6])
