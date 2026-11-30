"""T-001: HTTP-контракт POST /orders — коды, конверт ошибок и схема ответа."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.contract_schema import load_schema, validate
from app.main import create_app
from app.orders.send import OrderResponse
from app.mcp.client import MCPThrottled, MCPTimeout, MCPUnavailable
from app.service.errors import OrderRejected, PriceOutOfBounds


def body(**overrides: Any) -> dict[str, Any]:
    payload = {
        "accountId": "acc-1",
        "instrument": {"ticker": "RNFT", "classCode": "TQBR"},
        "direction": "buy",
        "quantity": 1,
        "orderType": "limit",
        "price": "87.65",
        "idempotencyKey": str(uuid.uuid4()),
    }
    payload.update(overrides)
    return payload


def response_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "orderId": "ord-1",
        "status": "EXECUTION_REPORT_STATUS_NEW",
        "instrument": {"ticker": "RNFT", "classCode": "TQBR"},
        "direction": "buy",
        "quantity": 1,
        "orderType": "limit",
        "price": "87.65",
        "executedLots": 0,
        "executedPrice": None,
        "commission": None,
        "createdAt": "2026-11-17T13:00:00Z",
        "warnings": [],
    }
    payload.update(overrides)
    return payload


def make_app(error: Exception | None = None) -> Any:
    app = create_app()

    class Sender:
        async def send(self, request: Any) -> OrderResponse:
            if error is not None:
                raise error
            return OrderResponse.model_validate(response_payload())

    app.state.order_sender = Sender()
    return app


async def call(app: Any, payload: dict[str, Any]) -> Any:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/orders", json=payload)


@pytest.mark.anyio
async def test_successful_order_passes_schema() -> None:
    app = make_app()

    response = await call(app, body())

    assert response.status_code == 200
    payload = response.json()
    assert payload["orderId"] == "ord-1"
    assert validate(payload, load_schema("orders.schema.json")) == []


@pytest.mark.anyio
async def test_price_out_of_bounds_maps_to_422() -> None:
    app = make_app(PriceOutOfBounds("Цена выше коридора стакана"))

    response = await call(app, body())

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "PRICE_OUT_OF_BOUNDS"


@pytest.mark.anyio
async def test_broker_rejection_maps_to_409() -> None:
    app = make_app(OrderRejected("Брокер отклонил заявку"))

    response = await call(app, body())

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ORDER_REJECTED"


@pytest.mark.anyio
async def test_invalid_order_type_and_price_rejected_by_model() -> None:
    app = make_app()

    response = await call(app, body(orderType="market"))

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


@pytest.mark.anyio
async def test_missing_idempotency_key_is_invalid() -> None:
    app = make_app()
    payload = body()
    payload.pop("idempotencyKey")

    response = await call(app, payload)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


@pytest.mark.anyio
async def test_accounts_are_listed_for_the_form() -> None:
    app = create_app()

    class Client:
        async def call_tool(self, name: str, arguments: Any = None, ttl_seconds: Any = None) -> Any:
            from app.mcp.client import ToolResult

            return ToolResult(
                tool=name,
                data={"accounts": [{"id": "acc-1", "name": "Брокерский", "type": "BROKER", "status": "OPEN"}]},
                cached=False,
                at="2026-11-17T13:00:00+00:00",
            )

    app.state.resolve_client = lambda: Client()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/accounts")

    assert response.status_code == 200
    assert response.json() == [{"id": "acc-1", "name": "Брокерский", "type": "BROKER", "status": "OPEN"}]

@pytest.mark.anyio
async def test_broker_timeout_maps_to_504_instead_of_500() -> None:
    """Таймаут брокера на отправке — код контракта MCP_TIMEOUT, а не внутренняя ошибка.

    Раньше /orders не маппил ошибки MCP: клиент получал 500 INTERNAL там, где контракт
    обещает 504, и по ответу нельзя было понять, что заявку надо повторить.
    """
    app = make_app(MCPTimeout("брокер не ответил"))

    response = await call(app, body())

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "MCP_TIMEOUT"


@pytest.mark.anyio
async def test_broker_unavailable_maps_to_503() -> None:
    app = make_app(MCPUnavailable("нет связи с MCP"))

    response = await call(app, body())

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MCP_UNAVAILABLE"


@pytest.mark.anyio
async def test_throttled_broker_is_503_not_500() -> None:
    """Ограничение частоты брокера — тоже недоступность с точки зрения контракта."""
    app = make_app(MCPThrottled("слишком часто"))

    response = await call(app, body())

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MCP_UNAVAILABLE"
