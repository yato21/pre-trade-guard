"""T-011: HTTP-слой /check — коды ответов и конверт ошибок."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Mapping

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.contract_schema import load_schema, validate
from app.main import create_app
from app.mcp.client import MCPTimeout, MCPUnavailable, ToolResult
from app.service.check_service import CheckService
from fakes.llm import FakeLLM, FakeLLMResponse


def q(units: str, nano: int = 0) -> dict[str, str | int]:
    return {"units": units, "nano": nano}


def request_body(**overrides: Any) -> dict[str, Any]:
    body = {
        "accountId": "acc-1",
        "instrument": {"ticker": "SBER", "classCode": "TQBR"},
        "direction": "buy",
        "quantity": 100,
        "orderType": "limit",
        "price": "300.15",
        "depth": 50,
        "horizonMinutes": 5,
    }
    body.update(overrides)
    return body


class FakeClient:
    def __init__(
        self,
        handlers: Mapping[str, Any],
        fail: frozenset[str] = frozenset(),
        timeouts: frozenset[str] = frozenset(),
    ) -> None:
        self.handlers = handlers
        self.fail = fail
        self.timeouts = timeouts
        self.calls: list[str] = []

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None) -> ToolResult:
        self.calls.append(name)
        if name in self.timeouts:
            raise MCPTimeout(f"MCP не ответил за 20 с при вызове {name}")
        if name in self.fail:
            raise MCPUnavailable(f"MCP недоступен при вызове {name}")
        handler = self.handlers.get(name, {})
        data = handler(dict(arguments or {})) if callable(handler) else handler
        return ToolResult(tool=name, data=data, cached=False, at="2026-11-17T09:30:00+00:00")


def handlers() -> dict[str, Any]:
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

    return {
        "invest_get_user_info": {"qualStatus": "QUAL_STATUS_QUALIFIED", "qualifiedForWorkWith": ["share", "bond"]},
        "invest_get_share": {
            "ticker": "SBER",
            "classCode": "TQBR",
            "instrumentUid": "uid-1",
            "assetUid": "asset-1",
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
        "invest_get_asset": {"asset": {"ticker": "SBER", "brand": {"uid": "brand-1"}}},
        "invest_get_brand": {"brand": {"sector": "financial"}},
        "invest_get_dividends": {"dividends": []},
        "invest_get_bond_events": {"events": []},
    }


@pytest.fixture
def app_with(fake: FakeClient):
    app = create_app()
    app.state.check_service = CheckService(
        client=fake,
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: uuid.UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )
    return app


async def call(app, body: dict[str, Any]) -> Any:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        return await http_client.post("/check", json=body)


@pytest.fixture
def fake(request) -> FakeClient:  # noqa: ANN001 - фабрика фикстуры
    return FakeClient(handlers())


async def test_successful_check_returns_contract(app_with) -> None:
    response = await call(app_with, request_body())

    assert response.status_code == 200
    payload = response.json()
    assert payload["contractVersion"] == 1
    assert [flag["id"] for flag in payload["flags"]] == ["slippage", "concentration", "margin", "costs", "eligibility"]
    assert not validate(payload, load_schema()), "ответ не проходит схему контракта"


async def test_invalid_request_returns_422_with_code(app_with) -> None:
    response = await call(app_with, request_body(quantity=0))

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


async def test_numeric_price_returns_422(app_with) -> None:
    response = await call(app_with, request_body(price=300.1))

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


async def test_price_outside_corridor_returns_422(app_with) -> None:
    response = await call(app_with, request_body(price="1000"))

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "PRICE_OUT_OF_BOUNDS"
    assert "верхней" in response.json()["error"]["message"]


async def test_non_positive_and_off_tick_price_return_422(app_with) -> None:
    for price in ("0", "300.105"):
        response = await call(app_with, request_body(price=price))
        assert response.status_code == 422, price
        assert response.json()["error"]["code"] == "PRICE_OUT_OF_BOUNDS", price


async def test_qualification_restricted_has_no_numbers() -> None:
    payloads = handlers()
    payloads["invest_get_user_info"] = {"qualStatus": "QUAL_STATUS_QUALIFIED", "qualifiedForWorkWith": ["bond"]}
    app = create_app()
    app.state.check_service = CheckService(client=FakeClient(payloads), clock=lambda: 0.0)

    response = await call(app, request_body())

    assert response.status_code == 403
    body = response.json()
    assert body["error"]["code"] == "QUALIFICATION_RESTRICTED"
    assert set(body) == {"error"}
    text = response.text
    assert "300.15" not in text
    assert "bestBid" not in text
    assert "slippageBps" not in text


async def test_missing_instrument_returns_404() -> None:
    payloads = handlers()
    payloads["invest_get_share"] = {}
    payloads["invest_get_bond"] = {}
    app = create_app()
    app.state.check_service = CheckService(client=FakeClient(payloads), clock=lambda: 0.0)

    response = await call(app, request_body())

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INSTRUMENT_NOT_FOUND"


async def test_mcp_unavailable_returns_503() -> None:
    app = create_app()
    app.state.check_service = CheckService(
        client=FakeClient(handlers(), fail=frozenset({"invest_get_portfolio"})), clock=lambda: 0.0
    )

    response = await call(app, request_body())

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MCP_UNAVAILABLE"


async def test_mcp_timeout_returns_504() -> None:
    app = create_app()
    app.state.check_service = CheckService(
        client=FakeClient(handlers(), timeouts=frozenset({"invest_get_orderbook"})), clock=lambda: 0.0
    )

    response = await call(app, request_body())

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "MCP_TIMEOUT"


async def test_point_currency_returns_unsupported_class_422() -> None:
    payloads = handlers()
    payloads["invest_get_share"] = {**payloads["invest_get_share"], "currency": "pt"}
    app = create_app()
    app.state.check_service = CheckService(client=FakeClient(payloads), clock=lambda: 0.0)

    response = await call(app, request_body())

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNSUPPORTED_INSTRUMENT_CLASS"


async def test_non_trading_status_is_200_with_eligibility_warning() -> None:
    payloads = handlers()
    payloads["invest_get_trading_statuses"] = {
        "tradingStatus": "SECURITY_TRADING_STATUS_NOT_AVAILABLE_FOR_TRADING",
        "limitOrderAvailableFlag": True,
        "marketOrderAvailableFlag": True,
        "bestpriceOrderAvailableFlag": True,
    }
    app = create_app()
    app.state.check_service = CheckService(client=FakeClient(payloads), clock=lambda: 0.0)

    response = await call(app, request_body())

    assert response.status_code == 200
    eligibility = next(flag for flag in response.json()["flags"] if flag["id"] == "eligibility")
    assert eligibility["severity"] == "warning"


async def test_empty_orderbook_returns_contract_error_not_raw_500() -> None:
    payloads = handlers()
    payloads["invest_get_orderbook"] = {
        "bids": [],
        "asks": [],
        "orderbookTs": "2026-11-17T09:30:00Z",
    }
    app = create_app()
    app.state.check_service = CheckService(client=FakeClient(payloads), clock=lambda: 0.0)

    response = await call(app, request_body())

    assert response.status_code in (422, 503)
    body = response.json()
    assert body["error"]["code"] in ("MCP_UNAVAILABLE", "INVALID_REQUEST")
    assert "Internal Server Error" not in response.text


async def test_missing_portfolio_returns_account_not_found() -> None:
    payloads = handlers()
    payloads.pop("invest_get_portfolio", None)
    app = create_app()
    app.state.check_service = CheckService(client=FakeClient(payloads), clock=lambda: 0.0)

    response = await call(app, request_body())

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_FOUND"


async def test_unknown_error_returns_internal_envelope(app_with, monkeypatch) -> None:
    async def boom(*args, **kwargs):
        raise RuntimeError("секретный сбой")

    monkeypatch.setattr(app_with.state.check_service, "check", boom)

    response = await call(app_with, request_body())

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL"
    assert "секретный сбой" not in response.text


# ── Текст карточки: отдельный запрос, шаблон и деградация (T-004) ─────────────


async def call_narrative(app, body: dict[str, Any]) -> Any:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        return await http_client.post("/check/narrative", json=body)


def narrative_llm(*responses: Any) -> FakeLLM:
    """Двойник модели для маршрута текста."""
    return FakeLLM(responses=list(responses))


async def test_narrative_returns_model_text_with_sources(app_with) -> None:
    """Текст приходит отдельным запросом, а вызовы инструментов видны в источниках."""
    app_with.state.llm_client = narrative_llm(
        FakeLLMResponse(
            content=None,
            tool_calls=[
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "invest_get_orderbook", "arguments": {"instrumentId": "SBER_TQBR"}},
                }
            ],
            finish_reason="tool_calls",
            ttft_ms=95.0,
        ),
        FakeLLMResponse(content="Сбербанк: издержки 3 б.п. по расчёту.", ttft_ms=110.0),
    )

    response = await call_narrative(app_with, request_body())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["text"] == "Сбербанк: издержки 3 б.п. по расчёту."
    assert body["degraded"] is False
    assert [source["tool"] for source in body["sources"]] == ["invest_get_orderbook"]
    assert body["ttftMs"] == 95.0
    assert body["contractVersion"] == 1
    # Проверка схемы возвращает список нарушений: пустой список означает соответствие.
    assert validate(body, load_schema()) == []


async def test_narrative_without_model_gives_template(app_with) -> None:
    """Без настроенной модели карточка получает шаблонный текст и пометку деградации."""
    app_with.state.llm_client = None

    response = await call_narrative(app_with, request_body())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is True
    assert "SBER" in body["text"] and "Заявка" in body["text"]
    assert body["sources"] == []


async def test_narrative_rejects_invented_numbers(app_with) -> None:
    """Число, которого нет в расчёте, отменяет текст модели: клиент получает шаблон."""
    app_with.state.llm_client = narrative_llm(
        FakeLLMResponse(content="Заявка исполнится с вероятностью 87 процентов.")
    )

    response = await call_narrative(app_with, request_body())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is True
    assert "87" not in body["text"]


async def test_narrative_survives_model_error(app_with) -> None:
    """Ошибка модели не ломает запрос: отдаётся шаблон с пометкой."""
    app_with.state.llm_client = narrative_llm(MCPTimeout("модель молчит"))

    response = await call_narrative(app_with, request_body())

    assert response.status_code == 200, response.text
    assert response.json()["degraded"] is True


async def test_narrative_survives_broken_timeout_setting(app_with, monkeypatch) -> None:
    """Мусор в LLM_TIMEOUT не превращает отказ модели в 500: маршрут передаёт дефолт.

    Фабрика клиента подменяется: тест проверяет проводку, а не создаёт настоящий клиент
    (иначе привязка логгера ломает тесты перехвата логов в соседнем файле).
    """
    from app.api import routes
    from app.llm.client import DEFAULT_LLM_TIMEOUT_SECONDS

    seen: dict[str, Any] = {}

    def factory(**kwargs: Any) -> None:
        seen.update(kwargs)
        return None

    monkeypatch.setattr(routes, "create_llm_client", factory)
    monkeypatch.setenv("LLM_TIMEOUT", "пять секунд")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    if hasattr(app_with.state, "llm_client"):
        del app_with.state.llm_client

    response = await call_narrative(app_with, request_body())

    assert response.status_code == 200, response.text
    assert response.json()["degraded"] is True
    assert seen["timeout_seconds"] == DEFAULT_LLM_TIMEOUT_SECONDS, "опечатка даёт значение по умолчанию"


# ── C-014 T-006: расследование аномалии ──


def handlers_with_big_portfolio() -> dict[str, Any]:
    """Тот же снимок, но портфель большой: заявка не переводит долю через порог."""
    payloads = handlers()
    payloads["invest_get_broker_account_margin"] = {
        **payloads["invest_get_broker_account_margin"],
        "liquidPortfolio": q("10000000"),
    }
    return payloads


def handlers_with_near_dividend() -> dict[str, Any]:
    """Ответы MCP с дивидендной отсечкой через два дня: детектор обязан заметить событие."""
    payloads = handlers()
    payloads["invest_get_share_dividends"] = {
        "dividends": [{"paymentDate": "2026-11-19", "dividendNet": {"units": 1, "nano": 0}}]
    }
    return payloads


def app_with_payloads(payloads: dict[str, Any]):
    app = create_app()
    app.state.check_service = CheckService(
        client=FakeClient(payloads),
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: uuid.UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )
    return app


async def post_json(app, path: str, body: dict[str, Any]) -> Any:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        return await http_client.post(path, json=body)


async def test_investigate_calm_order_has_no_facts_and_no_model_calls(app_with) -> None:
    """Спокойная заявка: пустые аномалии и факты, ноль обращений к модели."""
    from fakes.llm import FakeLLM

    app = app_with_payloads(handlers_with_big_portfolio())
    app.state.llm_client = FakeLLM()

    response = await post_json(app, "/check/investigate", request_body())

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["anomalies"] == []
    assert payload["facts"] == []
    assert payload["text"] == ""
    assert payload["degraded"] is False
    assert app.state.llm_client.recorded_calls() == [], "на спокойной заявке модель не нужна"


async def test_investigate_anomaly_collects_evidence_and_text() -> None:
    """Аномалия: модель собирает доказательство и пишет объяснение по нему."""
    from fakes.llm import FakeLLM, FakeLLMResponse

    app = app_with_payloads(handlers_with_near_dividend())
    app.state.llm_client = FakeLLM(responses=[
        FakeLLMResponse(
            tool_calls=[{
                "id": "c1",
                "type": "function",
                "function": {"name": "invest_get_share_dividends", "arguments": {"instrumentId": "SBER_TQBR"}},
            }],
            finish_reason="tool_calls",
            ttft_ms=100.0,
        ),
        FakeLLMResponse(content="Дивидендная отсечка через два дня: событие попадает в горизонт.", ttft_ms=80.0),
    ])

    response = await post_json(app, "/check/investigate", request_body())

    assert response.status_code == 200, response.text
    payload = response.json()
    kinds = [anomaly["kind"] for anomaly in payload["anomalies"]]
    assert "near_event" in kinds, kinds
    assert payload["facts"] and payload["facts"][0]["tool"] == "invest_get_share_dividends"
    assert payload["facts"][0]["summary"]
    assert "отсечка" in payload["text"]
    assert payload["degraded"] is False
    assert payload["sources"] and payload["sources"][0]["tool"] == "invest_get_share_dividends"


async def test_investigate_without_model_degrades_visibly(monkeypatch) -> None:
    """Без модели расследование не падает: ответ с видимой незавершённостью."""
    from app.api import routes

    app = app_with_payloads(handlers_with_near_dividend())
    monkeypatch.setattr(routes, "create_llm_client", lambda **kwargs: None)
    if hasattr(app.state, "llm_client"):
        del app.state.llm_client

    response = await post_json(app, "/check/investigate", request_body())

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["degraded"] is True
    assert payload["reason"] == "disabled"
    assert payload["text"] == ""
    assert "near_event" in [anomaly["kind"] for anomaly in payload["anomalies"]]


# ── C-009: версия в пути, CORS и необязательный текст флага ──


async def post_path(app, path: str, body: dict[str, Any]) -> Any:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        return await http_client.post(path, json=body)


async def test_versioned_and_legacy_paths_agree(app_with) -> None:
    """Версия в пути и прежний адрес отвечают одинаково."""
    versioned = await post_path(app_with, "/v1/check", request_body())
    legacy = await post_path(app_with, "/check", request_body())

    assert versioned.status_code == legacy.status_code == 200
    assert versioned.json() == legacy.json()


async def test_legacy_paths_are_marked_deprecated() -> None:
    """Прежние адреса помечены устаревшими, версия в пути — нет."""
    app = create_app()
    schema = app.openapi()
    versioned_deprecated = [p for p in schema["paths"] if p.startswith("/v1/")]
    legacy_deprecated = [
        route.deprecated
        for route in app.routes
        if getattr(route, "path", "").startswith("/check") and getattr(route, "deprecated", None) is not None
    ]

    assert versioned_deprecated, "маршруты версии должны существовать"
    assert all(flag is True for flag in legacy_deprecated), "прежние адреса помечены устаревшими"


async def test_cors_disabled_without_origins(app_with) -> None:
    """Без списка origin CORS-заголовков нет."""
    transport = ASGITransport(app=app_with, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.options(
            "/v1/check", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"}
        )

    assert "access-control-allow-origin" not in response.headers


async def test_cors_allows_configured_origin(fake: FakeClient) -> None:
    """При заданном origin приходит разрешение, и запрос проходит."""
    from app.config import Settings

    app = create_app(Settings(token="test-token", cors_origins=("http://localhost:5173",)))
    app.state.check_service = CheckService(
        client=fake,
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: uuid.UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.post(
            "/v1/check", json=request_body(), headers={"Origin": "http://localhost:5173"}
        )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


# ── C-017: доля сектора ──


async def test_sector_share_counts_same_sector_positions(app_with) -> None:
    """Доля сектора складывает позиции того же сектора, а не только саму бумагу."""
    payloads = handlers()
    payloads["invest_get_portfolio"]["positions"].append({
        "instrumentUid": "uid-2",
        "ticker": "VTBR",
        "classCode": "TQBR",
        "quantity": q("100"),
        "currentPrice": q("100"),
        "instrumentType": "share",
    })
    app = create_app()
    app.state.check_service = CheckService(
        client=FakeClient(payloads),
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: uuid.UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )

    response = await post_path(app, "/v1/check", request_body())

    flags = {flag["id"]: flag for flag in response.json()["flags"]}
    concentration = flags["concentration"]
    assert "sectorAfter" in concentration["values"], "доля сектора посчитана"
    assert concentration["values"]["sectorAfter"] > concentration["values"]["shareAfter"], (
        "доля сектора включает вторую бумагу того же сектора"
    )
    assert "сектор" in concentration["message"].lower()
    assert not any("сектор" in warning.lower() and "не рассчитан" in warning.lower()
                   for warning in response.json()["warnings"])


async def test_sector_share_absent_when_lookup_incomplete(app_with) -> None:
    """Если сектор позиции не получен, доля сектора не считается и видно предупреждение."""
    payloads = handlers()
    # Статика бумаги приходит как обычно, но без идентификатора актива: цепочка сектора обрывается.
    payloads["invest_get_share"] = {
        key: value for key, value in payloads["invest_get_share"].items() if key != "assetUid"
    }
    app = create_app()
    app.state.check_service = CheckService(
        client=FakeClient(payloads),
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: uuid.UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )

    response = await post_path(app, "/v1/check", request_body())

    flags = {flag["id"]: flag for flag in response.json()["flags"]}
    assert "sectorAfter" not in flags["concentration"]["values"]
    assert any("сектор" in warning.lower() for warning in response.json()["warnings"])


async def test_money_position_does_not_change_sector_share(app_with) -> None:
    """Крупная валютная позиция не влияет на долю сектора."""
    payloads = handlers()
    payloads["invest_get_portfolio"]["positions"].append({
        "instrumentUid": "uid-cash", "ticker": "RUB000UTSTOM", "classCode": "CETS",
        "quantity": q("-5000000"), "currentPrice": q("1"), "instrumentType": "currency",
    })
    app = create_app()
    app.state.check_service = CheckService(
        client=FakeClient(payloads),
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: uuid.UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )

    response = await post_path(app, "/v1/check", request_body())

    flags = {flag["id"]: flag for flag in response.json()["flags"]}
    concentration = flags["concentration"]
    assert concentration["values"]["sectorAfter"] == concentration["values"]["shareAfter"], (
        "кроме бумаги заявки в том же секторе позиций нет"
    )


# ── C-020: направление сделки в концентрации ──


async def test_sell_reduces_concentration_and_buy_increases_it(app_with) -> None:
    """Продажа уменьшает долю, покупка увеличивает; ниже нуля доля не опускается."""
    app = app_with

    shares = {}
    for direction, quantity in (("buy", 10), ("sell", 10), ("sell", 500)):
        body = dict(request_body())
        body["direction"] = direction
        body["quantity"] = quantity
        answer = await call(app, body)
        assert answer.status_code == 200, answer.text
        flag = next(item for item in answer.json()["flags"] if item["id"] == "concentration")
        shares[(direction, quantity)] = flag

    # Позиция 50 акций по 300 ₽ = 15 000 ₽ при ликвидной части 100 000 ₽: доля до сделки 15%.
    assert shares[("buy", 10)]["values"]["shareAfter"] > 15, "покупка увеличивает долю"
    assert shares[("sell", 10)]["values"]["shareAfter"] < 15, "продажа уменьшает долю"
    assert (
        shares[("sell", 10)]["values"]["shareAfter"] < shares[("buy", 10)]["values"]["shareAfter"]
    ), "направление влияет на результат"
    assert shares[("sell", 10)]["severity"] != "warning", "сокращение позиции не предупреждает"
    assert shares[("sell", 500)]["values"]["shareAfter"] == 0, "доля не уходит ниже нуля"


# ── C-021: вырожденные свечи деградируют, а не отклоняют заявку ──


async def test_flat_daily_candles_degrade_instead_of_422(app_with) -> None:
    """Нет движения в свечах: остаток не оценён, ответ успешный, внутренних имён нет."""
    payloads = handlers()
    original = payloads["invest_get_candles"]

    def flat(arguments: Mapping[str, Any]) -> dict[str, Any]:
        if arguments.get("interval") == "day":
            return {
                "candles": [
                    {
                        "time": f"2026-11-{13 + index:02d}T00:00:00Z",
                        "open": q("100"), "high": q("100"), "low": q("100"),
                        "close": q("100"), "volume": q("1000"),
                    }
                    for index in range(3)
                ]
            }
        return original(arguments)

    payloads["invest_get_candles"] = flat
    app = app_with
    app.state.check_service = CheckService(client=FakeClient(payloads), clock=lambda: 0.0)
    body = dict(request_body())
    body["orderType"] = "market"
    body.pop("price", None)
    body["quantity"] = 1000  # заявка больше видимого стакана: остаток требует экстраполяции

    answer = await call(app, body)

    assert answer.status_code == 200, answer.text
    data = answer.json()
    assert data["execution"]["asIs"]["estimated"] is True
    assert data["execution"]["asIs"]["impactExtraBps"] == 0
    assert data["execution"]["asIs"]["impactExtraRangeBps"] is None
    assert any("не оценён" in warning for warning in data["warnings"])
    assert "sigma_d" not in answer.text and "V_d" not in answer.text

@pytest.mark.anyio
async def test_journal_failure_does_not_break_check(app_with, monkeypatch) -> None:
    """Сбой журнала не ломает проверку — и не превращается в 500 из-за логгера.

    В обработчике сбоя журнала обращались к неопределённому `log`: вместо «проверка прошла,
    запись не удалась» клиент получал 500 INTERNAL. Тест держит обещание «журнал не вправе
    ломать обработку запроса».
    """

    from app.api import routes

    class BrokenStore:
        def append(self, **_kwargs: object) -> None:
            raise RuntimeError("диск закончился")

    monkeypatch.setattr(routes, "journal_store", lambda app: BrokenStore())

    response = await call(app_with, request_body())

    assert response.status_code == 200
