"""T-004: рыночный снимок — стакан, свечи, статика, торговый статус."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Mapping

import pytest

from app.market.snapshot import (
    MarketError,
    UnsupportedInstrumentClass,
    build_snapshot,
    daily_stats,
    normalize_orderbook,
    parse_candles,
    parse_instrument,
    parse_quotation,
    parse_trading_status,
    windows,
)
from app.mcp.client import ToolResult, MCPUnavailable

BASE_TIME = datetime(2026, 11, 17, 9, 30, tzinfo=timezone.utc)


def q(units: str, nano: int = 0) -> dict[str, str | int]:
    return {"units": units, "nano": nano}


def orderbook_payload() -> dict[str, Any]:
    return {
        "bids": [
            {"price": q("300", 50_000_000), "quantity": q("10")},
            {"price": q("300"), "quantity": q("0")},
            {"price": q("299", 950_000_000), "quantity": q("25")},
            {"price": q("299", 900_000_000), "quantity": q("40")},
        ],
        "asks": [
            {"price": q("300", 150_000_000), "quantity": q("12")},
            {"price": q("300", 200_000_000), "quantity": q("30")},
        ],
        "limitUp": q("324", 100_000_000),
        "limitDown": q("276", 200_000_000),
        "orderbookTs": "2026-11-17T09:30:00Z",
    }


def share_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ticker": "SBER",
        "classCode": "TQBR",
        "instrumentUid": "uid-1",
        "lot": 10,
        "minPriceIncrement": {"units": "0", "nano": 10_000_000},
        "currency": "rub",
        "apiTradeAvailableFlag": True,
        "instrumentKind": "INSTRUMENT_TYPE_SHARE",
    }
    payload.update(overrides)
    return payload


def candle_rows(count: int, start: datetime, step_minutes: int, base: float) -> list[dict[str, Any]]:
    rows = []
    for index in range(count):
        price = base + index
        rows.append(
            {
                "time": (start + timedelta(minutes=index * step_minutes)).isoformat().replace("+00:00", "Z"),
                "open": q(str(index + 100)),
                "high": q(str(index + 101)),
                "low": q(str(index + 99)),
                "close": q(str(round(price))),
                "volume": q("1000"),
            }
        )
    return rows


class FakeClient:
    """Подмена MCP-клиента: отдаёт заранее заданные ответы и пишет вызовы."""

    def __init__(self, handlers: Mapping[str, Any], fail: frozenset[str] = frozenset()) -> None:
        self.handlers = handlers
        self.fail = fail
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None) -> ToolResult:
        payload = dict(arguments or {})
        self.calls.append((name, payload))
        if name in self.fail:
            raise MCPUnavailable(f"MCP недоступен при вызове {name}")
        handler = self.handlers[name]
        data = handler(payload) if callable(handler) else handler
        return ToolResult(tool=name, data=data, cached=False, at="2026-11-17T09:30:00Z")


def default_handlers() -> dict[str, Any]:
    def candles(arguments: Mapping[str, Any]) -> dict[str, Any]:
        if "DAY" in str(arguments.get("interval")):
            return {
                "candles": [
                    {"time": "2026-11-13T00:00:00Z", "open": q("98"), "high": q("102"), "low": q("97"), "close": q("100"), "volume": q("1000")},
                    {"time": "2026-11-14T00:00:00Z", "open": q("100"), "high": q("112"), "low": q("99"), "close": q("110"), "volume": q("2000")},
                    {"time": "2026-11-17T00:00:00Z", "open": q("110"), "high": q("111"), "low": q("98"), "close": q("99"), "volume": q("3000")},
                ]
            }
        return {"candles": candle_rows(12, BASE_TIME, 1, base=300.0)}

    return {
        "invest_get_share": share_payload(),
        "invest_get_orderbook": orderbook_payload(),
        "invest_get_candles": candles,
        "invest_get_trading_statuses": {
            "tradingStatus": "SECURITY_TRADING_STATUS_NORMAL_TRADING",
            "limitOrderAvailableFlag": True,
            "marketOrderAvailableFlag": True,
            "bestpriceOrderAvailableFlag": True,
        },
    }


def test_parse_quotation_handles_units_and_nano() -> None:
    assert parse_quotation({"units": "300", "nano": 500_000_000}) == Decimal("300.5")
    assert parse_quotation({"units": "-1", "nano": -500_000_000}) == Decimal("-1.5")
    assert parse_quotation("300.10") == Decimal("300.10")
    assert parse_quotation(7) == Decimal("7")


def test_normalize_orderbook_drops_empty_levels_and_slices_depth() -> None:
    book = normalize_orderbook(orderbook_payload(), depth=2)

    assert [level.price for level in book.bids] == [Decimal("300.05"), Decimal("299.95")]
    assert book.bid_levels == 2
    assert book.best_bid == Decimal("300.05")
    assert book.best_ask == Decimal("300.15")
    assert book.mid == Decimal("300.10")
    assert abs(book.spread_bps - Decimal("3.3322")) < Decimal("0.001")
    assert book.limit_up == Decimal("324.1")
    assert book.limit_down == Decimal("276.2")
    assert book.orderbook_ts == BASE_TIME


def test_normalize_orderbook_rejects_empty_and_crossed_book() -> None:
    with pytest.raises(MarketError, match="пуст"):
        normalize_orderbook({"bids": [], "asks": [], "orderbookTs": "2026-11-17T09:30:00Z"})

    crossed = orderbook_payload()
    crossed["bids"] = [{"price": q("300", 200_000_000), "quantity": q("10")}]
    with pytest.raises(MarketError, match="скрещен"):
        normalize_orderbook(crossed)


def test_point_priced_instrument_is_unsupported() -> None:
    with pytest.raises(UnsupportedInstrumentClass):
        normalize_orderbook(orderbook_payload(), price_currency="pt")
    with pytest.raises(UnsupportedInstrumentClass):
        parse_instrument(share_payload(currency="pt"))


def test_parse_candles_sorts_and_rejects_empty() -> None:
    payload = {"candles": list(reversed(candle_rows(3, BASE_TIME, 1, base=300.0)))}
    candles = parse_candles(payload)

    assert [candle.at for candle in candles] == sorted(candle.at for candle in candles)
    assert candles[0].close == Decimal("300")
    with pytest.raises(MarketError, match="Нет свечей"):
        parse_candles({"candles": []})


def test_windows_split_without_overlap() -> None:
    candles = parse_candles({"candles": candle_rows(10, BASE_TIME, 1, base=300.0)})

    split = windows(candles, 3)

    assert len(split) == 3
    assert all(len(window) == 3 for window in split)
    assert split[0][0].at == candles[0].at
    assert split[1][0].at == candles[3].at


def test_daily_stats_match_manual_calculation() -> None:
    candles = parse_candles(
        {
            "candles": [
                {"time": "2026-11-13T00:00:00Z", "open": q("100"), "high": q("100"), "low": q("100"), "close": q("100"), "volume": q("1000")},
                {"time": "2026-11-14T00:00:00Z", "open": q("110"), "high": q("110"), "low": q("110"), "close": q("110"), "volume": q("2000")},
                {"time": "2026-11-17T00:00:00Z", "open": q("99"), "high": q("99"), "low": q("99"), "close": q("99"), "volume": q("3000")},
            ]
        }
    )

    stats = daily_stats(candles)

    assert stats.sigma_d == Decimal("0.1")
    assert stats.volume_d == Decimal("2000")
    assert stats.bars == 3


def test_parse_instrument_reads_lot_and_tick() -> None:
    instrument = parse_instrument(share_payload())

    assert instrument.lot_size == 10
    assert instrument.tick_size == Decimal("0.01")
    assert instrument.price_currency == "rub"
    assert instrument.api_trade_available is True


def test_parse_trading_status_tolerates_missing_fields() -> None:
    status = parse_trading_status({})

    assert status.status is None
    assert status.limit_orders is None
    assert status.normal is False


async def test_build_snapshot_collects_everything() -> None:
    client = FakeClient(default_handlers())

    snapshot = await build_snapshot(client, ticker="SBER", class_code="TQBR", depth=50)

    assert snapshot.instrument.lot_size == 10
    assert snapshot.book.best_ask == Decimal("300.15")
    assert len(snapshot.candles_1m) == 12
    assert len(snapshot.candles_daily) == 3
    assert snapshot.daily.sigma_d == Decimal("0.1")
    assert snapshot.trading.normal is True
    assert snapshot.warnings == ()
    assert len(snapshot.sources) == 5
    assert all(entry["cached"] is False for entry in snapshot.sources)
    names = [name for name, _ in client.calls]
    assert names.count("invest_get_candles") == 2
    orderbook_args = next(args for name, args in client.calls if name == "invest_get_orderbook")
    assert orderbook_args == {"instrumentId": "uid-1", "depth": 50}


async def test_missing_trading_status_is_a_warning_not_a_failure() -> None:
    client = FakeClient(default_handlers(), fail=frozenset({"invest_get_trading_statuses"}))

    snapshot = await build_snapshot(client, ticker="SBER", class_code="TQBR")

    assert snapshot.trading.status is None
    assert any("Торговый статус недоступен" in warning for warning in snapshot.warnings)


async def test_futures_are_unsupported() -> None:
    handlers = default_handlers()
    handlers["invest_get_share"] = share_payload(instrumentKind="INSTRUMENT_TYPE_FUTURES")
    client = FakeClient(handlers)

    with pytest.raises(UnsupportedInstrumentClass):
        await build_snapshot(client, ticker="SF", class_code="SPBFUT")


def test_parse_real_mcp_shapes() -> None:
    instrument = parse_instrument(
        {
            "instrument": {
                "ticker": "SBER",
                "classCode": "TQBR",
                "lot": 1,
                "minPriceIncrement": {"value": "0.01"},
                "currency": "rub",
                "assetUid": "asset-1",
                "apiTradeAvailableFlag": True,
            }
        }
    )
    book = normalize_orderbook(
        {
            "bids": [{"price": {"value": "296.84"}, "quantity": "1233"}],
            "asks": [{"price": {"value": "296.85"}, "quantity": "9251"}],
            "limitUp": {"value": "321.07"},
            "limitDown": {"value": "270.43"},
            "orderbookTs": "2026-11-17T12:44:09.716401Z",
            "priceCurrency": "rub",
        }
    )
    status = parse_trading_status(
        {
            "tradingStatuses": [
                {
                    "tradingStatus": "SECURITY_TRADING_STATUS_NORMAL_TRADING",
                    "limitOrderAvailableFlag": True,
                    "marketOrderAvailableFlag": True,
                    "bestpriceOrderAvailableFlag": True,
                }
            ]
        }
    )

    assert instrument.lot_size == 1
    assert instrument.tick_size == Decimal("0.01")
    assert instrument.asset_uid == "asset-1"
    assert book.best_bid == Decimal("296.84")
    assert book.bids[0].quantity == Decimal("1233")
    assert book.limit_up == Decimal("321.07")
    assert status.normal is True


# ── Облигации: инструмент статики выбирается по классу, а не «акция всегда» ──


class _StubMCP:
    """Заглушка MCP: отдаёт заготовки и падает на заданных инструментах."""

    def __init__(self, answers: Mapping[str, Any], fail: frozenset[str] = frozenset()) -> None:
        self.answers = answers
        self.fail = fail
        self.calls: list[str] = []

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None,
                        ttl_seconds: float | None = None) -> ToolResult:
        self.calls.append(name)
        if name in self.fail:
            raise MCPUnavailable(f"Инструмент {name} вернул isError: Instrument not found")
        return ToolResult(tool=name, data=self.answers.get(name, {}), cached=False,
                          at="2026-11-17T09:30:00+00:00")


def test_instrument_tool_picks_bond_by_class() -> None:
    """Класс облигации ведёт к инструменту облигаций, класс акции — к акции."""
    from app.market.snapshot import instrument_tool

    assert instrument_tool("TQOB") == "invest_get_bond"
    assert instrument_tool("TQCB") == "invest_get_bond"
    assert instrument_tool("tqob") == "invest_get_bond"
    assert instrument_tool("TQBR") == "invest_get_share"
    assert instrument_tool(None) == "invest_get_share"


async def test_bond_static_falls_back_when_share_fails() -> None:
    """Облигация грузится через свой инструмент: отказ акции не должен ломать запрос.

    Раньше вызов акции возвращал ошибку, и до запасного варианта выполнение не доходило —
    облигации отвечали 503.
    """
    from app.market.snapshot import load_instrument_static

    client = _StubMCP(
        answers={"invest_get_bond": {"instrument": {"ticker": "SU26243RMFS4", "classCode": "TQOB", "lot": 1}}},
        fail=frozenset({"invest_get_share"}),
    )
    sources: list[Mapping[str, Any]] = []

    instrument = await load_instrument_static(
        client, {"instrumentId": "SU26243RMFS4_TQOB", "idType": "INSTRUMENT_ID_TYPE_TICKER"}, "TQOB", sources
    )

    assert instrument is not None and instrument.ticker == "SU26243RMFS4"
    assert client.calls[0] == "invest_get_bond", "для TQOB сразу берём инструмент облигаций"
    assert [source["tool"] for source in sources] == ["invest_get_bond"]


async def test_share_static_does_not_touch_bond_tool() -> None:
    """Акция грузится инструментом акции: лишнего вызова нет."""
    from app.market.snapshot import load_instrument_static

    client = _StubMCP(answers={"invest_get_share": {"instrument": {"ticker": "SBER", "classCode": "TQBR", "lot": 1}}})
    sources: list[Mapping[str, Any]] = []

    instrument = await load_instrument_static(
        client, {"instrumentId": "SBER_TQBR", "idType": "INSTRUMENT_ID_TYPE_TICKER"}, "TQBR", sources
    )

    assert instrument is not None and instrument.ticker == "SBER"
    assert client.calls == ["invest_get_share"]


async def test_unknown_class_falls_back_to_bond_after_share_error() -> None:
    """Класс неизвестен: сначала акция, при отказе — облигация (страховка от новых классов)."""
    from app.market.snapshot import load_instrument_static

    client = _StubMCP(
        answers={"invest_get_bond": {"instrument": {"ticker": "SU26243RMFS4", "classCode": "TQOB", "lot": 1}}},
        fail=frozenset({"invest_get_share"}),
    )
    sources: list[Mapping[str, Any]] = []

    instrument = await load_instrument_static(
        client, {"instrumentId": "SU26243RMFS4_TQOB", "idType": "INSTRUMENT_ID_TYPE_TICKER"}, "", sources
    )

    assert instrument is not None and instrument.ticker == "SU26243RMFS4"
    assert client.calls == ["invest_get_share", "invest_get_bond"]


async def test_provider_failure_is_not_reported_as_missing_instrument() -> None:
    """Отказ обоих инструментов поднимает ошибку MCP, а не превращается в «бумаги нет»."""
    from app.market.snapshot import load_instrument_static
    from app.mcp.client import MCPError

    client = _StubMCP(answers={}, fail=frozenset({"invest_get_share", "invest_get_bond"}))
    sources: list[Mapping[str, Any]] = []

    with pytest.raises(MCPError) as error:
        await load_instrument_static(
            client, {"instrumentId": "SBER_TQBR", "idType": "INSTRUMENT_ID_TYPE_TICKER"}, "TQBR", sources
        )

    assert "Instrument" in str(error.value) or "MCP" in type(error.value).__name__

class _ViewAwareMCP:
    """Заглушка, которая кладёт шаг цены в ответ только если он запрошен.

    Так ведёт себя настоящий сервер: без `MARKET_DATA` в `responseView` поля
    `minPriceIncrement` в ответе нет, и раньше код молча брал 0.01 (C-029).
    """

    def __init__(self, tick_value: str = "0.5") -> None:
        self.tick_value = tick_value
        self.arguments: list[Mapping[str, Any]] = []

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        ttl_seconds: float | None = None,
    ) -> ToolResult:
        payload = dict(arguments or {})
        self.arguments.append(payload)
        view = payload.get("responseView") or []
        instrument: dict[str, Any] = {
            "ticker": "LKOH",
            "classCode": "TQBR",
            "uid": "uid-lkoh",
            "lot": 1,
        }
        if "MARKET_DATA" in view:
            instrument["minPriceIncrement"] = {"value": self.tick_value}
        return ToolResult(
            tool=name, data={"instrument": instrument}, cached=False, at="2026-11-17T09:30:00+00:00"
        )


async def test_share_static_asks_for_market_data_and_reads_real_tick() -> None:
    """Шаг цены приходит от брокера, а не из подстановки 0.01.

    Тест падает, если из набора полей убрать `MARKET_DATA`: заглушка перестаёт отдавать
    `minPriceIncrement`, и вместо 0.5 получается 0.01.
    """
    from app.market.snapshot import load_instrument_static

    client = _ViewAwareMCP(tick_value="0.5")
    sources: list[Mapping[str, Any]] = []

    instrument = await load_instrument_static(
        client, {"instrumentId": "LKOH_TQBR", "idType": "INSTRUMENT_ID_TYPE_TICKER"}, "TQBR", sources
    )

    assert instrument is not None
    assert "MARKET_DATA" in client.arguments[0]["responseView"], "акция обязана запрашивать рыночные данные"
    assert instrument.tick_size == Decimal("0.5"), "шаг цены берётся из ответа брокера"
