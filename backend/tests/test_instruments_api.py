"""T-004: ручки каталога — поиск, избранное, карточка и коды 404/409/429/503.

Ответы ручек проверяются схемой `contract/instruments.schema.json`: контракт не должен расходиться
с тем, что реально отдаёт сервис. Фиктивный MCP переиспользуется из тестов сервиса — там же лежат
записанные ответы.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.contract_schema import load_schema, validate
from app.instruments.service import InstrumentCatalog
from app.main import create_app
from app.mcp.budget import InstrumentsBudget
from app.mcp.client import MCPError, MCPUnavailable
from test_instrument_catalog import FakeCaller, catalog_handlers, fixture

SCHEMA = load_schema("instruments.schema.json")


def build_app(caller: FakeCaller, budget: InstrumentsBudget | None = None) -> Any:
    """Приложение с подставленным каталогом: ручки проверяются без сети и без токена."""
    app = create_app()
    app.state.instrument_catalog = InstrumentCatalog(call=caller, budget=budget)
    return app


async def get(app: Any, path: str) -> Any:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


def assert_contract(payload: dict[str, Any]) -> None:
    errors = validate(payload, SCHEMA)
    assert not errors, "ответ не проходит схему каталога:\n" + "\n".join(errors)


async def test_search_returns_contract_items() -> None:
    response = await get(build_app(FakeCaller(catalog_handlers())), "/v1/instruments?query=SBER")

    assert response.status_code == 200
    payload = response.json()
    assert_contract(payload)
    assert payload["contractVersion"] == 1
    assert [item["ticker"] for item in payload["items"]] == [
        "SBER",
        "QUAL",
        "NFL",
        "TMOS",
        "SU26238RMFS4",
    ]
    sber = payload["items"][0]
    assert (sber["name"], sber["kind"], sber["classCode"]) == ("Сбербанк", "share", "TQBR")
    assert sber["lotSize"] is None, "поиск не ходит за карточкой"


async def test_empty_query_returns_favorites() -> None:
    caller = FakeCaller(catalog_handlers())
    response = await get(build_app(caller), "/v1/instruments")

    assert response.status_code == 200
    payload = response.json()
    assert_contract(payload)
    assert [item["ticker"] for item in payload["items"]] == ["SBER", "GAZP"]
    assert caller.names() == ["invest_get_favorite_instruments"]


async def test_kinds_limits_the_answer() -> None:
    response = await get(
        build_app(FakeCaller(catalog_handlers())),
        "/v1/instruments?query=SBER&kinds=etf&kinds=bond",
    )

    assert response.status_code == 200
    payload = response.json()
    assert_contract(payload)
    assert [item["ticker"] for item in payload["items"]] == ["TMOS", "SU26238RMFS4"]
    assert {item["kind"] for item in payload["items"]} == {"etf", "bond"}


async def test_limit_caps_the_answer() -> None:
    response = await get(build_app(FakeCaller(catalog_handlers())), "/v1/instruments?query=SBER&limit=1")

    assert response.status_code == 200
    payload = response.json()
    assert_contract(payload)
    assert len(payload["items"]) == 1


@pytest.mark.parametrize("limit", ["0", "51", "-1"])
async def test_limit_outside_bounds_is_invalid_request(limit: str) -> None:
    response = await get(build_app(FakeCaller(catalog_handlers())), f"/v1/instruments?query=SBER&limit={limit}")

    assert response.status_code == 422
    payload = response.json()
    assert payload["error"]["code"] == "INVALID_REQUEST"
    assert_contract(payload)


async def test_unknown_kind_is_invalid_request() -> None:
    response = await get(build_app(FakeCaller(catalog_handlers())), "/v1/instruments?query=SBER&kinds=futures")

    assert response.status_code == 422
    payload = response.json()
    assert payload["error"]["code"] == "INVALID_REQUEST"
    assert_contract(payload)


async def test_card_returns_contract_instrument() -> None:
    response = await get(build_app(FakeCaller(catalog_handlers())), "/v1/instruments/uid-sber")

    assert response.status_code == 200
    payload = response.json()
    assert_contract(payload)
    instrument = payload["instrument"]
    assert (instrument["ticker"], instrument["name"]) == ("SBER", "Сбербанк")
    assert instrument["lotSize"] == 10
    assert instrument["tickSize"] == "0.01"
    assert instrument["currency"] == "rub"
    assert instrument["tradingStatus"] == "SECURITY_TRADING_STATUS_NORMAL_TRADING"
    assert instrument["apiTradeAvailable"] is True


async def test_deprecated_path_without_v1_still_works() -> None:
    response = await get(build_app(FakeCaller(catalog_handlers())), "/instruments?query=SBER")

    assert response.status_code == 200
    assert_contract(response.json())


async def test_unknown_uid_returns_404() -> None:
    error = MCPError("Инструмент не найден")
    caller = FakeCaller(errors={"invest_get_share": error, "invest_get_etf": error, "invest_get_bond": error})
    response = await get(build_app(caller), "/v1/instruments/uid-missing")

    assert response.status_code == 404
    payload = response.json()
    assert payload["error"]["code"] == "INSTRUMENT_NOT_FOUND"
    assert_contract(payload)


async def test_not_tradable_returns_409_with_reason() -> None:
    caller = FakeCaller({"invest_get_share": fixture("card-not-tradable.json")})
    response = await get(build_app(caller), "/v1/instruments/uid-off")

    assert response.status_code == 409
    payload = response.json()
    assert payload["error"]["code"] == "INSTRUMENT_NOT_TRADABLE"
    assert "не торгуется через API" in payload["error"]["message"]
    assert_contract(payload)


async def test_mcp_unavailable_returns_503() -> None:
    caller = FakeCaller(errors={"invest_get_share": MCPUnavailable("MCP недоступен")})
    response = await get(build_app(caller), "/v1/instruments/uid-sber")

    assert response.status_code == 503
    payload = response.json()
    assert payload["error"]["code"] == "MCP_UNAVAILABLE"
    assert_contract(payload)


async def test_exhausted_budget_returns_429_with_retry_after() -> None:
    caller = FakeCaller(catalog_handlers())
    budget = InstrumentsBudget(per_minute=5, search_per_minute=0)
    response = await get(build_app(caller, budget), "/v1/instruments?query=SBER")

    assert response.status_code == 429
    payload = response.json()
    assert payload["error"]["code"] == "INSTRUMENTS_BUDGET_EXHAUSTED"
    assert_contract(payload)
    retry_after = response.headers["Retry-After"]
    assert retry_after.isdigit() and int(retry_after) >= 1
    assert caller.calls == [], "отказ по бюджету не доходит до MCP"


def test_catalog_and_budget_come_from_settings() -> None:
    """Продовый путь: каталог и бюджет собираются из настроек, а не из значений внутри ручки."""
    from app.api.routes import instrument_catalog
    from app.config import Settings

    app = create_app(
        Settings(
            token="test-token",
            cors_origins=(),
            instruments_per_minute=7,
            instruments_search_per_minute=3,
        )
    )
    catalog = instrument_catalog(app)

    assert catalog is app.state.instrument_catalog
    assert app.state.instruments_budget.remaining() == 7
    assert app.state.instruments_budget.remaining("search") == 3
