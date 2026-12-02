"""Идентификация бумаги для статики: акция, облигация и фонд у брокера — разные формы запроса.

Замер 30.11.2026 на живой песочнице: склейка "TICKER_CLASS" находит акцию, но облигация
и фонд по ней не находятся; статика ждёт тикер и класс отдельными полями, а фонд живёт
в invest_get_etf. Без этих правил /check по облигации и фонду отвечал 503.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.account.snapshot import build_account_snapshot
from app.api.schemas import CheckRequest
from app.main import create_app
from app.market.snapshot import load_instrument_static, parse_instrument
from app.mcp.budget import CHECK, InstrumentsBudgetExhausted
from app.service.check_service import CheckService
from app.mcp.client import MCPToolError, ToolResult as _ToolResult
from fakes.mcp import FakeClient, handlers


class BudgetExhaustedClient:
    """Клиент, у которого бюджет исчерпан на любом вызове, кроме профиля.

    Профиль нужен, чтобы отказ случился именно в счётном снимке, а не на квалификационном гейте.
    """

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def call_tool(self, name, arguments=None, ttl_seconds=None, priority=CHECK):  # noqa: ANN001
        self.calls.append(name)
        if name == "invest_get_user_info":
            return _ToolResult(tool=name, data=handlers()["invest_get_user_info"], cached=False,
                              at="2026-11-30T10:00:00+00:00")
        raise InstrumentsBudgetExhausted(21, CHECK)


def bond_request() -> CheckRequest:
    return CheckRequest.model_validate({
        "accountId": "acc-1",
        "instrument": {"ticker": "SU26238RMFS4", "classCode": "TQOB"},
        "direction": "buy",
        "quantity": 10,
        "orderType": "market",
    })


def bond_static() -> dict:
    return {"instrument": {"ticker": "SU26238RMFS4", "classCode": "TQOB", "lot": 1, "minPriceIncrement": {"value": "0.001"}}}


async def test_static_identity_keeps_ticker_and_class_apart() -> None:
    """Статика получает тикер и класс отдельными полями, а не склейкой."""
    client = FakeClient({"invest_get_bond": bond_static()})
    service = CheckService(client=client, clock=lambda: 0.0)

    await service._load_instrument(bond_request(), [])

    arguments = dict(dict(client.call_args)["invest_get_bond"])
    assert arguments["instrumentId"] == "SU26238RMFS4"
    assert arguments["classCode"] == "TQOB"
    assert arguments["idType"] == "INSTRUMENT_ID_TYPE_TICKER"


async def test_etf_is_found_when_share_and_bond_miss() -> None:
    """Фонд ищется третьим методом: по классу площадки его от акции не отличить."""
    client = FakeClient({
        "invest_get_share": {},
        "invest_get_bond": {},
        "invest_get_etf": {"instrument": {"ticker": "TMOS@", "classCode": "SPBRU", "lot": 1}},
    })
    identity = {"instrumentId": "TMOS@", "classCode": "SPBRU", "idType": "INSTRUMENT_ID_TYPE_TICKER"}

    instrument = await load_instrument_static(client, identity, "SPBRU", [])

    assert instrument is not None
    assert instrument.ticker == "TMOS@"
    assert "invest_get_etf" in client.calls


async def test_static_kind_follows_the_tool_not_the_default() -> None:
    """Тип бумаги берётся из метода статики: иначе квалификация облигации считается как акция."""
    client = FakeClient({"invest_get_bond": bond_static()})
    identity = {"instrumentId": "SU26238RMFS4", "classCode": "TQOB", "idType": "INSTRUMENT_ID_TYPE_TICKER"}

    instrument = await load_instrument_static(client, identity, "TQOB", [])

    assert instrument is not None
    assert instrument.instrument_kind == "INSTRUMENT_TYPE_BOND"


def test_parse_instrument_keeps_explicit_kind() -> None:
    parsed = parse_instrument({"ticker": "TMOS@", "classCode": "SPBRU", "lot": 1}, kind="INSTRUMENT_TYPE_ETF")

    assert parsed.instrument_kind == "INSTRUMENT_TYPE_ETF"


async def test_budget_exhaustion_in_account_snapshot_is_not_account_missing() -> None:
    """Исчерпанный бюджет остаётся 429: 404 «счёт не найден» уводит клиента не туда."""
    with pytest.raises(InstrumentsBudgetExhausted):
        await build_account_snapshot(
            BudgetExhaustedClient(),
            account_id="acc-1",
            ticker="SBER",
            class_code="TQBR",
            instrument_uid="uid-1",
            direction="buy",
            quantity=10,
            price=__import__("decimal").Decimal("300.15"),
        )


async def test_api_reports_budget_exhaustion_as_429_with_retry_after() -> None:
    """HTTP-слой отдаёт контрактный 429 и заголовок Retry-After."""
    app = create_app()
    app.state.check_service = CheckService(client=BudgetExhaustedClient(), clock=lambda: 0.0)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.post("/check", json={
            "accountId": "acc-1",
            "instrument": {"ticker": "SBER", "classCode": "TQBR"},
            "direction": "buy",
            "quantity": 10,
            "orderType": "market",
        })

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "INSTRUMENTS_BUDGET_EXHAUSTED"
    assert response.headers["Retry-After"] == "21"

class ToolErrorClient:
    """Клиент, у которого статика отвечает isError с заданным кодом."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.calls: list[str] = []

    async def call_tool(self, name, arguments=None, ttl_seconds=None, priority=CHECK):  # noqa: ANN001
        self.calls.append(name)
        if name == "invest_get_user_info":
            return _ToolResult(tool=name, data=handlers()["invest_get_user_info"], cached=False,
                               at="2026-11-30T10:00:00+00:00")
        raise MCPToolError(name, self.kind, "Instrument not found")


async def test_missing_instrument_returns_404_not_503() -> None:
    """Брокер отвечает NOT_FOUND на статику — это 404, а не недоступность сервиса."""
    app = create_app()
    app.state.check_service = CheckService(client=ToolErrorClient("NOT_FOUND"), clock=lambda: 0.0)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.post("/check", json={
            "accountId": "acc-1",
            "instrument": {"ticker": "ZZZZ", "classCode": "TQBR"},
            "direction": "buy",
            "quantity": 10,
            "orderType": "market",
        })

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INSTRUMENT_NOT_FOUND"


async def test_other_tool_error_stays_unavailable() -> None:
    """INVALID_ARGUMENT — не «бумаги нет»: клиент получает 503, а не ложный 404."""
    app = create_app()
    app.state.check_service = CheckService(client=ToolErrorClient("INVALID_ARGUMENT"), clock=lambda: 0.0)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.post("/check", json={
            "accountId": "acc-1",
            "instrument": {"ticker": "SBER", "classCode": "TQBR"},
            "direction": "buy",
            "quantity": 10,
            "orderType": "market",
        })

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MCP_UNAVAILABLE"
