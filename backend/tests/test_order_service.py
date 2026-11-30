"""T-001: сервис отправки — аргументы MCP, идемпотентность, коридор цены и тик."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Mapping

import pytest

from app.mcp.client import MCPError, ToolResult
from app.orders.send import OrderRequest, OrderSender, build_order_arguments, parse_order_result
from app.service.errors import OrderRejected, PriceOutOfBounds


class FakeOrderClient:
    def __init__(self, response: Mapping[str, Any] | None = None, error: Exception | None = None) -> None:
        self.response = response or {
            "orderId": "ord-1",
            "executionReportStatus": "EXECUTION_REPORT_STATUS_NEW",
            "lotsExecuted": "0",
            "executedOrderPrice": {"currency": "rub", "value": "0"},
        }
        self.error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None) -> ToolResult:
        self.calls.append((name, dict(arguments or {})))
        if self.error is not None:
            raise self.error
        return ToolResult(tool=name, data=self.response, cached=False, at="2026-11-17T13:00:00+00:00")


class StubService:
    def __init__(self, client: FakeOrderClient) -> None:
        self.client = client

    async def check(self, request: Any) -> Any:
        return SimpleNamespace(
            instrument=SimpleNamespace(
                ticker="RNFT", class_code="TQBR", tick_size="0.01", instrument_uid="uid-rnft"
            ),
            book=SimpleNamespace(limit_up="100", limit_down="80"),
        )


def order(**overrides: Any) -> OrderRequest:
    body = {
        "accountId": "acc-1",
        "instrument": {"ticker": "RNFT", "classCode": "TQBR"},
        "direction": "buy",
        "quantity": 2,
        "orderType": "limit",
        "price": "87.65",
        "idempotencyKey": "key-0001",
    }
    body.update(overrides)
    return OrderRequest.model_validate(body)


def sender(client: FakeOrderClient) -> OrderSender:
    return OrderSender(StubService(client), clock=lambda: __import__("datetime").datetime(2026, 11, 17, 13, 0, 0))


def test_build_arguments_limit_order() -> None:
    arguments = build_order_arguments(order(), "RNFT_TQBR")

    assert arguments == {
        "accountId": "acc-1",
        "instrumentId": "RNFT_TQBR",
        "direction": "ORDER_DIRECTION_BUY",
        "orderType": "ORDER_TYPE_LIMIT",
        "quantity": 2,
        "timeInForce": "TIME_IN_FORCE_DAY",
        "confirmMarginTrade": False,
        "price": {"value": "87.65"},
        "priceType": "PRICE_TYPE_CURRENCY",
    }


def test_bond_limit_order_price_is_in_points() -> None:
    """Облигация торгуется в пунктах: без priceType брокер прочитает цену как рубли и отклонит."""
    from app.orders.send import price_type_for

    arguments = build_order_arguments(
        order(instrument={"ticker": "SU26238RMFS4", "classCode": "TQOB"}, price="50.83"), "SU26238RMFS4_TQOB"
    )

    assert arguments["priceType"] == "PRICE_TYPE_POINT"
    assert arguments["price"] == {"value": "50.83"}
    assert price_type_for("tqcb") == "PRICE_TYPE_POINT"
    assert price_type_for("TQBR") == "PRICE_TYPE_CURRENCY"


def test_bond_prefixes_match_market_snapshot() -> None:
    """Список классов облигаций один и тот же в отправке и в снимке рынка."""
    from app.market.snapshot import BOND_CLASS_PREFIXES
    from app.orders.send import BOND_CLASS_PREFIXES as ORDER_PREFIXES

    assert ORDER_PREFIXES == BOND_CLASS_PREFIXES


def test_market_order_has_no_price_and_confirm_flag() -> None:
    arguments = build_order_arguments(
        order(orderType="market", price=None, confirmMarginTrade=True, direction="sell"), "RNFT_TQBR"
    )

    assert "price" not in arguments
    assert arguments["confirmMarginTrade"] is True
    assert arguments["direction"] == "ORDER_DIRECTION_SELL"
    assert arguments["orderType"] == "ORDER_TYPE_MARKET"


async def test_send_returns_contract_and_creates_once() -> None:
    client = FakeOrderClient()
    service = sender(client)

    first = await service.send(order())
    second = await service.send(order())

    assert first.order_id == second.order_id == "ord-1"
    assert len([call for call in client.calls if call[0] == "invest_create_order"]) == 1
    assert first.executed_price is None
    assert first.commission is None
    assert first.status == "EXECUTION_REPORT_STATUS_NEW"


async def test_price_above_corridor_is_rejected_before_mcp() -> None:
    client = FakeOrderClient()
    service = sender(client)

    with pytest.raises(PriceOutOfBounds):
        await service.send(order(price="100.01"))

    assert client.calls == []


async def test_price_not_multiple_of_tick_is_rejected() -> None:
    client = FakeOrderClient()
    service = sender(client)

    with pytest.raises(PriceOutOfBounds):
        await service.send(order(price="87.655"))

    assert client.calls == []


async def test_broker_error_maps_to_order_rejected() -> None:
    client = FakeOrderClient(error=MCPError("Инструмент invest_create_order вернул isError"))
    service = sender(client)

    with pytest.raises(OrderRejected):
        await service.send(order())


def test_rejected_status_maps_to_order_rejected() -> None:
    response = parse_order_result(
        {"orderId": "ord-2", "executionReportStatus": "EXECUTION_REPORT_STATUS_REJECTED"},
        order(),
        "2026-11-17T13:00:00Z",
    )

    assert response.status.endswith("REJECTED")
    assert Decimal(response.price or "0") == Decimal("87.65")


async def test_idempotency_survives_restart(tmp_path) -> None:
    client = FakeOrderClient()
    store = tmp_path / "orders-idempotency.json"

    first = await OrderSender(StubService(client), store_path=store).send(order())
    second = await OrderSender(StubService(client), store_path=store).send(order())

    assert first.order_id == second.order_id
    assert len([call for call in client.calls if call[0] == "invest_create_order"]) == 1
    assert store.exists()


async def test_same_key_with_different_body_is_rejected() -> None:
    client = FakeOrderClient()
    service = sender(client)

    await service.send(order())
    with pytest.raises(OrderRejected, match="другой заявки"):
        await service.send(order(quantity=3))

    assert len([call for call in client.calls if call[0] == "invest_create_order"]) == 1


async def test_idempotency_fingerprint_survives_restart(tmp_path) -> None:
    client = FakeOrderClient()
    store = tmp_path / "orders-idempotency.json"

    await OrderSender(StubService(client), store_path=store).send(order())
    restarted = OrderSender(StubService(client), store_path=store)

    with pytest.raises(OrderRejected, match="другой заявки"):
        await restarted.send(order(quantity=3))

    assert len([call for call in client.calls if call[0] == "invest_create_order"]) == 1
