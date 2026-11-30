"""Двойник MCP-клиента и заготовки ответов песочницы для тестов бэкенда.

Лежит вне продакшн-модулей по тому же правилу, что и `fakes/llm.py`: тестовый двойник не должен
попадать в граф зависимостей приложения. Здесь только транспорт и записанные ответы — правила
предметной области двойник не воспроизводит.

Раньше `FakeClient`, `handlers()`, `q()` и тело запроса были скопированы в `test_api.py` и
`test_service.py`, а `q()` ещё и в `test_account_snapshot.py` / `test_market_snapshot.py`.
Копии расходились (у одной был `timeouts`, у другой — бренд в активе), поэтому тесты начинали
проверять разные миры. Здесь один набор, общий для всех.
"""

from __future__ import annotations

from typing import Any, Mapping

from app.mcp.client import MCPTimeout, MCPUnavailable, ToolResult

AT = "2026-11-17T09:30:00+00:00"


def q(units: str, nano: int = 0) -> dict[str, str | int]:
    """Денежная величина в форме песочницы: units + nano."""
    return {"units": units, "nano": nano}


class FakeClient:
    """Подмена MCP-клиента: отдаёт заготовки, пишет вызовы и умеет падать по имени инструмента.

    `calls` — имена в порядке вызова (короткая форма для большинства проверок);
    `call_args` — те же вызовы с аргументами; `call_ttls` — запрошенный TTL.
    """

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
        self.call_args: list[tuple[str, dict[str, Any]]] = []
        self.call_ttls: list[float | None] = []

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        ttl_seconds: float | None = None,
    ) -> ToolResult:
        payload = dict(arguments or {})
        self.calls.append(name)
        self.call_args.append((name, payload))
        self.call_ttls.append(ttl_seconds)
        if name in self.timeouts:
            raise MCPTimeout(f"MCP не ответил за 20 с при вызове {name}")
        if name in self.fail:
            raise MCPUnavailable(f"MCP недоступен при вызове {name}")
        handler = self.handlers.get(name, {})
        data = handler(payload) if callable(handler) else handler
        return ToolResult(tool=name, data=data, cached=False, at=AT)


def handlers(**overrides: Any) -> dict[str, Any]:
    """Полный набор ответов песочницы для одной заявки SBER (лимитная покупка)."""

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

    base: dict[str, Any] = {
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
    base.update(overrides)
    return base


def request_payload(**overrides: Any) -> dict[str, Any]:
    """Тело POST /check, которое песочница принимает без правок."""
    payload: dict[str, Any] = {
        "accountId": "acc-1",
        "instrument": {"ticker": "SBER", "classCode": "TQBR"},
        "direction": "buy",
        "quantity": 100,
        "orderType": "limit",
        "price": "300.15",
        "depth": 50,
        "horizonMinutes": 5,
    }
    payload.update(overrides)
    return payload