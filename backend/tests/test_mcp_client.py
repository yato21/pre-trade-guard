"""T-002: MCP-клиент — разбор JSON и SSE, одна инициализация, кэш, журнал источников, ошибки."""

from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
import pytest

from app.config import Settings
from app.mcp.budget import CHECK, SEARCH, InstrumentsBudget, InstrumentsBudgetExhausted
from app.mcp.client import MCPClient, MCPError, MCPThrottled, MCPTimeout, MCPToolError, MCPUnavailable

Handler = Callable[[httpx.Request], Awaitable[httpx.Response]]

# Заглушка бандла: require_ca_bundle проверяет только существование файла.
DUMMY_CA = Path(tempfile.gettempdir()) / "pretrade-test-ca.pem"
DUMMY_CA.write_text("-----BEGIN CERTIFICATE-----\n-----END CERTIFICATE-----\n", encoding="utf-8")


def rpc_tool_error(kind: str, message: str) -> httpx.Response:
    """Ответ сервера с isError: тело причины в текстовом блоке, как у живого MCP."""
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "isError": True,
            "content": [{"type": "text", "text": json.dumps({"type": kind, "message": message})}],
        },
    }
    return httpx.Response(200, json=body)


def rpc_result(payload: dict[str, Any], *, sse: bool = False) -> httpx.Response:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": json.dumps(payload)}]},
    }
    if sse:
        text = "event: message\ndata: " + json.dumps(body) + "\n\n"
        return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})
    return httpx.Response(200, json=body)


class Recorder:
    """Транспорт-заглушка: пишет запросы и отдаёт ответы по методу JSON-RPC."""

    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.requests: list[dict[str, Any]] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        self.requests.append(body)
        return await self.handler(request)

    def methods(self) -> list[str]:
        return [entry.get("method", "") for entry in self.requests]


def make_client(
    transport: Handler,
    *,
    ttl: dict[str, float] | None = None,
    budget: InstrumentsBudget | None = None,
) -> tuple[MCPClient, Recorder]:
    recorder = Recorder(transport)
    settings = Settings(
        token="secret-token",
        base_url="https://sandbox.example/mcp",
        ca_bundle=DUMMY_CA,
    )
    client = MCPClient(
        settings,
        transport=httpx.MockTransport(recorder),
        ttl_by_tool=ttl,
        sleep=lambda _seconds: asyncio.sleep(0),
        budget=budget,
    )
    return client, recorder


async def default_handler(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if body["method"] == "initialize":
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"capabilities": {}}})
    if body["method"] == "notifications/initialized":
        return httpx.Response(202, json={})
    return rpc_result({"money": "100.50", "lots": 3})


async def test_call_tool_parses_json_response() -> None:
    client, recorder = make_client(default_handler)

    result = await client.call_tool("invest_get_orderbook", {"instrumentId": "SBER_TQBR"})

    assert result.data == {"money": "100.50", "lots": 3}
    assert result.cached is False
    assert result.tool == "invest_get_orderbook"
    # Время вызова приходит в самом результате: отдельный журнал внутри клиента не нужен,
    # он рос бы без предела на всё время жизни процесса.
    assert result.at.endswith("Z"), "общая отметка времени: ISO-8601 UTC с суффиксом Z"
    assert recorder.methods().count("initialize") == 1


async def test_call_tool_parses_sse_response() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] == "tools/call":
            return rpc_result({"bestBid": "300.10"}, sse=True)
        return await default_handler(request)

    client, _ = make_client(handler)

    result = await client.call_tool("invest_get_orderbook", {"depth": 50})

    assert result.data == {"bestBid": "300.10"}


async def test_initialize_happens_once_per_process() -> None:
    client, recorder = make_client(default_handler)

    await client.call_tool("invest_get_orderbook", {"depth": 10})
    await client.call_tool("invest_get_share", {"ticker": "SBER"})

    assert recorder.methods().count("initialize") == 1
    assert recorder.methods().count("notifications/initialized") == 1
    assert recorder.methods().count("tools/call") == 2


async def test_cache_hit_skips_network_and_marks_cached() -> None:
    client, recorder = make_client(default_handler, ttl={"invest_get_orderbook": 60.0})

    first = await client.call_tool("invest_get_orderbook", {"depth": 50})
    second = await client.call_tool("invest_get_orderbook", {"depth": 50})

    assert recorder.methods().count("tools/call") == 1
    assert first.cached is False
    assert second.cached is True
    assert second.data == first.data
    assert (first.cached, second.cached) == (False, True)


async def test_cache_key_includes_arguments() -> None:
    client, recorder = make_client(default_handler, ttl={"invest_get_orderbook": 60.0})

    await client.call_tool("invest_get_orderbook", {"depth": 10})
    await client.call_tool("invest_get_orderbook", {"depth": 20})

    assert recorder.methods().count("tools/call") == 2


async def test_check_calls_spend_the_instruments_budget() -> None:
    """Проверка расходует тот же лимит: после per_minute вызовов инструментов сервиса отказ."""
    budget = InstrumentsBudget(per_minute=3, search_per_minute=1)
    client, _ = make_client(default_handler, budget=budget)

    for depth in (1, 2, 3):
        await client.call_tool("invest_get_orderbook", {"depth": depth}, priority=CHECK)

    assert budget.remaining(CHECK) == 0
    with pytest.raises(InstrumentsBudgetExhausted) as error:
        await client.call_tool("invest_get_orderbook", {"depth": 4}, priority=CHECK)
    assert error.value.scope == CHECK


async def test_search_priority_leaves_the_check_reserve() -> None:
    """Поиск тратит только свою долю, и после её исчерпания проверка продолжает проходить."""
    budget = InstrumentsBudget(per_minute=90, search_per_minute=1)
    client, _ = make_client(default_handler, budget=budget)

    await client.call_tool("invest_find_instrument", {"query": "SBER"}, priority=SEARCH)

    assert budget.remaining(CHECK) == 89
    assert budget.remaining(SEARCH) == 0
    with pytest.raises(InstrumentsBudgetExhausted) as error:
        await client.call_tool("invest_find_instrument", {"query": "GAZP"}, priority=SEARCH)
    assert error.value.scope == SEARCH

    await client.call_tool("invest_get_orderbook", {"depth": 1}, priority=CHECK)


async def test_cached_instrument_call_does_not_spend_budget() -> None:
    """Попадание в TTL-кэш не ходит в брокера и не занимает бюджет."""
    budget = InstrumentsBudget(per_minute=2, search_per_minute=1)
    client, _ = make_client(default_handler, ttl={"invest_get_share": 60.0}, budget=budget)

    await client.call_tool("invest_get_share", {"ticker": "SBER"})
    await client.call_tool("invest_get_share", {"ticker": "SBER"})

    assert budget.remaining(CHECK) == 1


async def test_non_instrument_tool_does_not_spend_budget() -> None:
    """Вызовы вне сервиса инструментов (например, отправка заявки) бюджет не занимают."""
    budget = InstrumentsBudget(per_minute=1, search_per_minute=0)
    client, _ = make_client(default_handler, budget=budget)

    await client.call_tool("invest_create_order", {"orderId": 1})
    await client.call_tool("invest_create_order", {"orderId": 2})

    assert budget.remaining(CHECK) == 1


async def test_client_without_budget_counts_nothing() -> None:
    """Без переданного бюджета клиент работает как раньше: счётчик не подключён."""
    client, recorder = make_client(default_handler)

    for depth in range(1, 6):
        await client.call_tool("invest_get_orderbook", {"depth": depth})

    assert recorder.methods().count("tools/call") == 5


async def test_timeout_raises_mcp_timeout_without_token() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] == "tools/call":
            raise httpx.ReadTimeout("timed out", request=request)
        return await default_handler(request)

    client, _ = make_client(handler)

    with pytest.raises(MCPTimeout) as error:
        await client.call_tool("invest_get_orderbook", {"depth": 10})

    message = str(error.value)
    assert "invest_get_orderbook" in message
    assert "secret-token" not in message


async def test_network_error_retried_twice_then_unavailable() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    client, recorder = make_client(handler)

    with pytest.raises(MCPUnavailable):
        await client.call_tool("invest_get_orderbook", {"depth": 10})

    assert recorder.methods().count("initialize") == 3


async def test_network_error_recovers_on_retry() -> None:
    attempts = {"count": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] == "initialize":
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise httpx.ConnectError("first attempt fails", request=request)
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"capabilities": {}}})
        return await default_handler(request)

    client, _ = make_client(handler)

    result = await client.call_tool("invest_get_orderbook", {"depth": 10})

    assert result.data["money"] == "100.50"
    assert attempts["count"] == 2


async def test_server_error_is_unavailable() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="upstream down")

    client, _ = make_client(handler)

    with pytest.raises(MCPUnavailable) as error:
        await client.call_tool("invest_get_orderbook", {"depth": 10})

    assert "503" in str(error.value)


async def test_json_rpc_error_is_mcp_error() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] == "tools/call":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32602, "message": "bad args"}},
            )
        return await default_handler(request)

    client, _ = make_client(handler)

    with pytest.raises(MCPError) as error:
        await client.call_tool("invest_get_orderbook", {"depth": 10})

    assert "bad args" in str(error.value)


async def test_request_url_has_no_trailing_slash() -> None:
    seen: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return await default_handler(request)

    client, _ = make_client(handler)
    await client.call_tool("invest_get_user_info", {})

    assert seen and all(path == "/mcp" for path in seen), seen


async def test_session_id_from_initialize_is_sent_back() -> None:
    headers: list[dict[str, str]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        headers.append(dict(request.headers))
        body = json.loads(request.content)
        if body["method"] == "initialize":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": body["id"], "result": {"capabilities": {}}},
                headers={"mcp-session-id": "sess-123"},
            )
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body.get("id"), "result": {"ok": True}})

    client, _ = make_client(handler)
    await client.call_tool("invest_get_user_info", {})

    assert headers[0].get("mcp-session-id") is None
    assert headers[-1].get("mcp-session-id") == "sess-123"
    assert headers[-1].get("mcp-protocol-version")


async def test_rate_limit_is_retried_with_pause() -> None:
    attempts = {"n": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"capabilities": {}}})
        if body["method"] == "notifications/initialized":
            return httpx.Response(202, json={})
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(429, headers={"retry-after": "0.01"}, json={"error": "too many"})
        return rpc_result({"ok": True})

    client, _ = make_client(handler)
    result = await client.call_tool("invest_get_user_info", {})

    assert result.data == {"ok": True}
    assert attempts["n"] == 3


async def test_rate_limit_exhausts_retries() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["method"] == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"capabilities": {}}})
        if body["method"] == "notifications/initialized":
            return httpx.Response(202, json={})
        return httpx.Response(429, headers={"retry-after": "0.01"}, json={"error": "too many"})

    client, _ = make_client(handler)

    with pytest.raises(MCPThrottled):
        await client.call_tool("invest_get_user_info", {})


async def test_tool_error_keeps_broker_code() -> None:
    """isError с кодом NOT_FOUND остаётся типизированной ошибкой инструмента, а не общим MCPError."""
    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if payload.get("method") == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": payload["id"], "result": {"capabilities": {}}})
        if payload.get("method") == "tools/call":
            return rpc_tool_error("NOT_FOUND", "Instrument not found")
        return httpx.Response(202)

    client = MCPClient(Settings(token="t", base_url="https://sandbox.example/mcp", ca_bundle=DUMMY_CA), transport=httpx.MockTransport(handler))

    with pytest.raises(MCPToolError) as error:
        await client.call_tool("invest_get_share", {"instrumentId": "ZZZZ", "classCode": "TQBR"})

    assert error.value.kind == "NOT_FOUND"
    assert "Instrument not found" in str(error.value)

async def test_concurrent_initialization_opens_one_session() -> None:
    """Параллельные снимки не должны открывать несколько MCP-сессий.

    Без замка холодный клиент делал по initialize на каждый одновременный вызов (до семи),
    а заголовок Mcp-Session-Id у них общий — вызов мог уйти в чужую сессию (ревью PR #56).
    """
    client, recorder = make_client(default_handler)

    await asyncio.gather(*(client.ensure_initialized() for _ in range(5)))

    assert recorder.methods().count("initialize") == 1
    assert recorder.methods().count("notifications/initialized") == 1
