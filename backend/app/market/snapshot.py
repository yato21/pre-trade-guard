# START_MODULE_CONTRACT
#   PURPOSE: Нормализовать рыночные данные MCP в Decimal: стакан, свечи, статика инструмента, торговый статус.
#   SCOPE: Разбор ответов invest_get_orderbook, invest_get_candles, invest_get_share, invest_get_bond,
#           invest_get_trading_statuses. Расчёты проскальзывания и вероятностей — в других модулях.
#   DEPENDS: M-MCP-CLIENT
#   LINKS: M-MARKET-SNAPSHOT, V-M-MARKET-SNAPSHOT
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   parse_quotation - Quotation MCP в Decimal
#   Level - уровень стакана: цена и количество
#   OrderBookView - нормализованный стакан с серединой и спредом
#   normalize_orderbook - срез глубины, отброс пустых уровней, mid и spreadBps
#   Candle - свеча с Decimal-ценами
#   parse_candles - свечи MCP в список Candle
#   windows - разбиение минутных свечей на окна заданной длины
#   DailyStats - sigma_d и V_d по дневным свечам
#   daily_stats - стандартное отклонение доходностей и средний объём
#   InstrumentStatic - lotSize, tickSize, доступность торговли, тип инструмента
#   parse_instrument - статика из invest_get_share или invest_get_bond
#   BOND_CLASS_PREFIXES - классы облигаций, которые грузятся отдельным инструментом
#   SHARE_VIEW - состав полей для запроса статики акции
#   BOND_VIEW - состав полей для запроса статики облигации
#   STATIC_TOOLS - методы статики по классам бумаг: акция, облигация, фонд
#   KIND_BY_STATIC_TOOL - тип бумаги по методу статики для квалификации
#   instrument_tool - имя инструмента статики по классу бумаги
#   load_instrument_static - статика с правильным инструментом и запасным вариантом
#   TradingStatus - статус и доступность типов заявок
#   parse_trading_status - статус из invest_get_trading_statuses
#   is_instrument_uid - признак того, что идентификатор бумаги — это UID, а не тикер
#   MarketSnapshot - полный рыночный снимок
#   build_snapshot - собрать снимок из MCP, принимая уже загруженную статику
#   MarketError - рыночные данные непригодны
#   UnsupportedInstrumentClass - класс инструмента вне границ C-001
# END_MODULE_MAP
"""Рыночный снимок.

Деньги и количества приходят из MCP строками и Quotation-объектами; внутри ядра они живут в Decimal,
а в строки превращаются только на границе сериализации. Пустые уровни стакана отбрасываются:
нулевое количество означает отсутствие заявки, а не нулевую цену.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
import asyncio
from statistics import mean
from typing import Any, Iterable, Mapping, Sequence

from app.clock import utc_now_iso
from app.mcp.client import MCPClient, MCPError, MCPToolError, call_with_source
from app.scalars import BPS, ZERO


class MarketError(RuntimeError):
    """Рыночные данные непригодны: пустой стакан, нет статики, битый ответ."""


class UnsupportedInstrumentClass(MarketError):
    """Класс инструмента вне границ C-001: цены в пунктах или неизвестная валюта."""


# START_CONTRACT: parse_quotation
#   PURPOSE: Перевести Quotation MCP (units и nano) или строку в Decimal без потери точности.
#   INPUTS: { value: Mapping | str | int | float | Decimal - значение из ответа MCP }
#   OUTPUTS: { Decimal - денежная величина }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_quotation
def parse_quotation(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, Mapping):
        if "value" in value:
            return Decimal(str(value["value"]))
        units = Decimal(str(value.get("units", "0") or "0"))
        nano = Decimal(str(value.get("nano", "0") or "0"))
        return units + nano / Decimal(1_000_000_000)
    if isinstance(value, bool):
        raise MarketError(f"Неожидаемое логическое значение вместо числа: {value!r}")
    if isinstance(value, (int, float, str)):
        return Decimal(str(value))
    raise MarketError(f"Не удалось разобрать число: {value!r}")


@dataclass(frozen=True)
class Level:
    price: Decimal
    quantity: Decimal


@dataclass(frozen=True)
class OrderBookView:
    bids: tuple[Level, ...]
    asks: tuple[Level, ...]
    best_bid: Decimal
    best_ask: Decimal
    mid: Decimal
    spread_bps: Decimal
    limit_up: Decimal | None
    limit_down: Decimal | None
    orderbook_ts: datetime
    price_currency: str

    @property
    def bid_levels(self) -> int:
        return len(self.bids)

    @property
    def ask_levels(self) -> int:
        return len(self.asks)


# START_CONTRACT: normalize_orderbook
#   PURPOSE: Срезать стакан до depth, выбросить пустые уровни, посчитать середину и спред в б.п.
#   INPUTS: { payload: Mapping - ответ invest_get_orderbook, depth: int - сколько уровней оставить,
#             price_currency: str - валюта цены инструмента }
#   OUTPUTS: { OrderBookView - нормализованный стакан }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: normalize_orderbook
def normalize_orderbook(payload: Mapping[str, Any], depth: int = 50, price_currency: str = "rub") -> OrderBookView:
    if depth < 1 or depth > 50:
        raise MarketError(f"depth вне диапазона 1..50: {depth}")
    if price_currency == "pt":
        raise UnsupportedInstrumentClass("Инструмент торгуется в пунктах: класс вне границ C-001")

    bids = _levels(payload.get("bids") or payload.get("bid") or [], depth)
    asks = _levels(payload.get("asks") or payload.get("ask") or [], depth)
    if not bids or not asks:
        raise MarketError("Стакан пуст: нет уровней bid или ask")

    best_bid = bids[0].price
    best_ask = asks[0].price
    if best_bid <= ZERO or best_ask <= ZERO:
        raise MarketError("Стакан содержит неположительную цену")
    if best_bid >= best_ask:
        raise MarketError(f"Стакан скрещен: bid {best_bid} не ниже ask {best_ask}")

    mid = (best_bid + best_ask) / 2
    spread_bps = BPS * (best_ask - best_bid) / mid

    return OrderBookView(
        bids=tuple(bids),
        asks=tuple(asks),
        best_bid=best_bid,
        best_ask=best_ask,
        mid=mid,
        spread_bps=spread_bps,
        limit_up=_optional_quotation(payload.get("limitUp")),
        limit_down=_optional_quotation(payload.get("limitDown")),
        orderbook_ts=_parse_timestamp(payload.get("orderbookTs") or payload.get("orderbook_ts")),
        price_currency=price_currency,
    )


def _levels(raw_levels: Iterable[Mapping[str, Any]], depth: int) -> list[Level]:
    levels: list[Level] = []
    for raw in raw_levels:
        price = parse_quotation(raw.get("price"))
        quantity = parse_quotation(raw.get("quantity", raw.get("qty", 0)))
        if quantity <= ZERO:
            continue
        levels.append(Level(price=price, quantity=quantity))
        if len(levels) >= depth:
            break
    return levels


def _optional_quotation(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    parsed = parse_quotation(value)
    return parsed if parsed > ZERO else None


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        text = value.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as error:
            raise MarketError(f"Не разобрать время стакана: {value!r}") from error
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    raise MarketError("В ответе стакана нет времени снимка")


@dataclass(frozen=True)
class Candle:
    at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


# START_CONTRACT: parse_candles
#   PURPOSE: Разобрать ответ invest_get_candles в список свечей с Decimal-ценами.
#   INPUTS: { payload: Mapping - ответ инструмента свечей, interval: str - 1min или day }
#   OUTPUTS: { list[Candle] - свечи по возрастанию времени }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_candles
def parse_candles(payload: Mapping[str, Any], interval: str = "1min") -> list[Candle]:
    raw = payload.get("candles") or payload.get("bars") or []
    candles = [
        Candle(
            at=_parse_timestamp(item.get("time") or item.get("ts")),
            open=parse_quotation(item.get("open")),
            high=parse_quotation(item.get("high")),
            low=parse_quotation(item.get("low")),
            close=parse_quotation(item.get("close")),
            volume=parse_quotation(item.get("volume", 0)),
        )
        for item in raw
    ]
    candles.sort(key=lambda candle: candle.at)
    if not candles:
        raise MarketError(f"Нет свечей интервала {interval}")
    return candles


# START_CONTRACT: windows
#   PURPOSE: Разбить минутные свечи на неперекрывающиеся окна длиной minutes.
#   INPUTS: { candles: Sequence[Candle] - минутный ряд, minutes: int - длина окна }
#   OUTPUTS: { list[list[Candle]] - окна }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: windows
def windows(candles: Sequence[Candle], minutes: int) -> list[list[Candle]]:
    if minutes < 1:
        raise MarketError(f"Длина окна должна быть положительной: {minutes}")
    return [list(candles[start:start + minutes]) for start in range(0, len(candles) - minutes + 1, minutes)]


@dataclass(frozen=True)
class DailyStats:
    sigma_d: Decimal
    volume_d: Decimal
    bars: int


# START_CONTRACT: daily_stats
#   PURPOSE: Посчитать стандартное отклонение дневных доходностей и средний дневной объём.
#   INPUTS: { candles: Sequence[Candle] - дневные свечи, максимум 60 }
#   OUTPUTS: { DailyStats - sigma_d, V_d и число баров }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: daily_stats
def daily_stats(candles: Sequence[Candle]) -> DailyStats:
    if len(candles) < 2:
        raise MarketError("Для sigma_d нужно минимум две дневные свечи")
    closes = [candle.close for candle in candles]
    returns = [closes[index] / closes[index - 1] - 1 for index in range(1, len(closes)) if closes[index - 1] > ZERO]
    if not returns:
        raise MarketError("Дневные свечи без положительных цен закрытия")
    average = mean(returns)
    variance = sum((value - average) ** 2 for value in returns) / len(returns)
    volumes = [candle.volume for candle in candles]
    return DailyStats(sigma_d=variance.sqrt(), volume_d=mean(volumes), bars=len(candles))


@dataclass(frozen=True)
class InstrumentStatic:
    ticker: str
    class_code: str
    instrument_uid: str
    lot_size: int
    tick_size: Decimal
    price_currency: str
    api_trade_available: bool
    instrument_kind: str
    asset_uid: str = ""


BOND_CLASS_PREFIXES = ("TQOB", "TQCB", "TQOD")
# MARKET_DATA обязателен: без него брокер не отдаёт minPriceIncrement, и шаг цены
# подставляется как 0.01 (у LKOH он 0.5, у AFKS 0.001 — замер в docs/evidence/C-029.md).
# Шаг участвует в защите лимита и уходит клиенту полем tickSize, поэтому набор полей
# сокращать нельзя.
SHARE_VIEW = {"responseView": ["IDENTIFIERS", "STATIC_DATA", "TRADING_FLAGS", "MARKET_DATA"]}
BOND_VIEW = {"responseView": ["FULL"]}
# Методы статики по классам бумаг: акция, облигация и фонд. Порядок задаёт приоритет, а не
# исчерпывающий список — промах по классу добирается следующими методами.
STATIC_TOOLS: tuple[str, str, str] = ("invest_get_share", "invest_get_bond", "invest_get_etf")
# Тип бумаги по методу статики: в ответе брокера поля instrumentKind нет, а от типа зависит
# квалификационный гейт (облигации и фонды — свои классы допуска).
KIND_BY_STATIC_TOOL: dict[str, str] = {
    "invest_get_share": "INSTRUMENT_TYPE_SHARE",
    "invest_get_bond": "INSTRUMENT_TYPE_BOND",
    "invest_get_etf": "INSTRUMENT_TYPE_ETF",
}


# START_CONTRACT: instrument_tool
#   PURPOSE: Выбрать инструмент статики по классу бумаги: у облигаций он свой.
#   INPUTS: { class_code: str | None - код класса, например TQBR или TQOB }
#   OUTPUTS: { str - имя инструмента MCP }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: instrument_tool
def instrument_tool(class_code: str | None) -> str:
    code = (class_code or "").upper()
    return "invest_get_bond" if code.startswith(BOND_CLASS_PREFIXES) else "invest_get_share"


# START_CONTRACT: is_instrument_uid
#   PURPOSE: Отличить UID бумаги от пары тикер_класс: песочница ждёт разные idType для этих форм.
#   INPUTS: { value: str | None - идентификатор из заявки или ответа статики }
#   OUTPUTS: { bool - похоже ли значение на UID }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: is_instrument_uid
def is_instrument_uid(value: str | None) -> bool:
    """UID отличается от тикера числом групп: в песочнице он состоит минимум из пяти частей."""
    return bool(value) and str(value).count("-") >= 4


# START_CONTRACT: load_instrument_static
#   PURPOSE: Загрузить статику инструмента правильным инструментом, а при промахе — следующими
#     как запасными: акция, облигация и фонд живут в разных методах брокера.
#   INPUTS: { client: MCPClient - клиент, identity: Mapping - идентификация бумаги,
#             class_code: str | None - код класса, sources: list - журнал вызовов }
#   OUTPUTS: { InstrumentStatic | None - статика или None }
#   SIDE_EFFECTS: [вызовы MCP]
# END_CONTRACT: load_instrument_static
async def load_instrument_static(
    client: MCPClient,
    identity: Mapping[str, Any],
    class_code: str | None,
    sources: list[Mapping[str, Any]],
) -> "InstrumentStatic | None":
    primary = instrument_tool(class_code)
    # Фонд по классу не отличить от акции (SPBRU — площадка, а не тип бумаги), поэтому после
    # двух профильных методов пробуем третий: иначе фонд не находится вовсе (замер 30.11.2026).
    order = [primary]
    order += [tool for tool in STATIC_TOOLS if tool != primary]
    first_error: MCPError | None = None
    for tool in order:
        view = BOND_VIEW if tool == "invest_get_bond" else SHARE_VIEW
        try:
            raw = await call_with_source(client, tool, {**identity, **view}, sources)
        except MCPToolError as error:
            # NOT_FOUND — «этот метод не знает такую бумагу», а не «сервис лежит»: перебираем
            # дальше и в конце отвечаем 404. Прочие ошибки инструмента поднимаем, если не найдём.
            if error.kind != "NOT_FOUND":
                first_error = first_error or error
            continue
        except MCPError as error:
            # Отказ провайдера не равен «бумаги нет»: ошибку запоминаем и поднимем, если ни один
            # инструмент не ответил. Иначе недоступность MCP выглядела бы как отсутствие инструмента.
            first_error = first_error or error
            continue
        instrument = parse_instrument(raw, kind=KIND_BY_STATIC_TOOL.get(tool)) if raw else None
        if instrument is not None and instrument.ticker:
            return instrument
    if first_error is not None:
        raise first_error
    return None


# START_CONTRACT: parse_instrument
#   PURPOSE: Достать лот, шаг цены и доступность торговли из invest_get_share, invest_get_bond
#     или invest_get_etf; тип бумаги приходит от метода статики, потому что в ответе его нет.
#   INPUTS: { payload: Mapping - ответ статики, kind: str | None - тип бумаги по методу статики }
#   OUTPUTS: { InstrumentStatic - статика инструмента }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_instrument
def parse_instrument(payload: Mapping[str, Any], kind: str | None = None) -> InstrumentStatic:
    if isinstance(payload.get("instrument"), Mapping):
        payload = payload["instrument"]
    currency = str(payload.get("currency") or payload.get("priceCurrency") or "rub").lower()
    if currency == "pt":
        raise UnsupportedInstrumentClass("Инструмент торгуется в пунктах: класс вне границ C-001")
    # Размер лота решает, во сколько раз отличается сумма заявки: без него брокерский ответ
    # неполон, и подставлять единицу — значит молча занизить деньги (проверка живого эталона 02.12).
    # Отсутствие поля и явный ноль — разные случаи: ноль должен попасть в проверку ниже,
    # иначе он превращается в «брокер не вернул лот» и маскирует дефект данных.
    lot_raw = payload.get("lot")
    if lot_raw is None:
        lot_raw = payload.get("lotSize")
    if lot_raw is None:
        raise MarketError("Брокер не вернул размер лота: без него сумма заявки неверна")
    lot_size = int(lot_raw)
    tick_raw = payload.get("minPriceIncrement") or payload.get("tickSize")
    tick_size = parse_quotation(tick_raw) if tick_raw is not None else Decimal("0.01")
    if lot_size < 1:
        raise MarketError(f"Некорректный размер лота: {lot_size}")
    if tick_size <= ZERO:
        raise MarketError(f"Некорректный шаг цены: {tick_size}")
    return InstrumentStatic(
        ticker=str(payload.get("ticker") or ""),
        class_code=str(payload.get("classCode") or payload.get("class_code") or ""),
        instrument_uid=str(
            payload.get("instrumentUid")
            or payload.get("uid")
            or f"{payload.get('ticker') or ''}_{payload.get('classCode') or ''}"
        ),
        lot_size=lot_size,
        tick_size=tick_size,
        price_currency=currency,
        api_trade_available=bool(payload.get("apiTradeAvailableFlag", True)),
        instrument_kind=str(payload.get("instrumentKind") or kind or "INSTRUMENT_TYPE_SHARE"),
        asset_uid=str(payload.get("assetUid") or ""),
    )


@dataclass(frozen=True)
class TradingStatus:
    status: str | None
    limit_orders: bool | None
    market_orders: bool | None
    bestprice_orders: bool | None


# START_CONTRACT: parse_trading_status
#   PURPOSE: Разобрать торговый статус и доступность типов заявок; отсутствие полей допустимо.
#   INPUTS: { payload: Mapping - ответ invest_get_trading_statuses }
#   OUTPUTS: { TradingStatus - статус с необязательными полями }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_trading_status
def parse_trading_status(payload: Mapping[str, Any]) -> TradingStatus:
    statuses = payload.get("tradingStatuses")
    if isinstance(statuses, list) and statuses and isinstance(statuses[0], Mapping):
        payload = statuses[0]
    raw = payload.get("tradingStatus") or payload.get("status")
    return TradingStatus(
        status=str(raw) if raw else None,
        limit_orders=_optional_bool(payload.get("limitOrderAvailableFlag")),
        market_orders=_optional_bool(payload.get("marketOrderAvailableFlag")),
        bestprice_orders=_optional_bool(payload.get("bestpriceOrderAvailableFlag")),
    )


def _optional_bool(value: Any) -> bool | None:
    return None if value is None else bool(value)


@dataclass(frozen=True)
class MarketSnapshot:
    instrument: InstrumentStatic
    book: OrderBookView
    candles_1m: tuple[Candle, ...]
    daily: DailyStats | None
    trading: TradingStatus
    warnings: tuple[str, ...] = field(default_factory=tuple)
    sources: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)


# START_CONTRACT: build_snapshot
#   PURPOSE: Собрать рыночный снимок из MCP: стакан, минутные и дневные свечи, статика, торговый статус.
#   INPUTS: { client: MCPClient - клиент MCP, ticker: str | None, class_code: str | None,
#             instrument_uid: str | None, depth: int - глубина стакана,
#             instrument: InstrumentStatic | None - уже загруженная статика, если она есть }
#   OUTPUTS: { MarketSnapshot - снимок с предупреждениями о деградациях }
#   SIDE_EFFECTS: [сетевые вызовы MCP через клиент; статика не запрашивается, если передана]
# END_CONTRACT: build_snapshot
async def build_snapshot(
    client: MCPClient,
    *,
    ticker: str | None = None,
    class_code: str | None = None,
    instrument_uid: str | None = None,
    depth: int = 50,
    instrument: InstrumentStatic | None = None,
) -> MarketSnapshot:
    if instrument is None and not instrument_uid and not (ticker and class_code):
        raise MarketError("Нужен instrumentUid либо пара ticker и classCode")

    warnings: list[str] = []
    sources: list[Mapping[str, Any]] = []
    instrument_id = instrument_uid or f"{ticker}_{class_code}"

    if instrument is None:
        # Статику просим профильным инструментом: класс бумаги решает, share это, bond или etf.
        if is_instrument_uid(instrument_uid):
            identity: dict[str, Any] = {"instrumentId": instrument_uid, "idType": "INSTRUMENT_ID_TYPE_UID"}
        else:
            # Брокер ждёт тикер и класс отдельными полями: склейка "TICKER_CLASS" проходит
            # только для акций, а облигация и фонд по ней не находятся (замер 30.11.2026).
            identity = {
                "instrumentId": ticker or "",
                "classCode": class_code or "",
                "idType": "INSTRUMENT_ID_TYPE_TICKER",
            }
            instrument_id = f"{ticker}_{class_code}" if ticker and class_code else instrument_id
        instrument = await load_instrument_static(client, identity, class_code, sources)
        if instrument is None:
            raise MarketError("Инструмент не найден по переданной идентификации")
    if instrument.instrument_kind in {"INSTRUMENT_TYPE_FUTURES", "INSTRUMENT_TYPE_OPTION"}:
        raise UnsupportedInstrumentClass(f"Класс {instrument.instrument_kind} вне границ C-001")
    if not instrument.api_trade_available:
        warnings.append("Инструмент недоступен для торговли через API (apiTradeAvailableFlag=false).")

    instrument_id = instrument.instrument_uid if instrument_uid is None else instrument_uid

    # Четыре независимых обращения к брокеру идут параллельно: стакан, минутные свечи, дневные
    # свечи и торговый статус друг от друга не зависят, а последовательно они складывались в
    # сумму задержек — холодная проверка выходила за цель 1,5 с (замер 30.11.2026).
    # У каждого вызова свой журнал источников, чтобы порядок в ответе не зависел от гонки.
    book_sources: list[Mapping[str, Any]] = []
    minute_sources: list[Mapping[str, Any]] = []
    daily_sources: list[Mapping[str, Any]] = []
    status_sources: list[Mapping[str, Any]] = []

    async def fetch_book() -> Any:
        return await call_with_source(
            client,
            "invest_get_orderbook",
            {"instrumentId": instrument_id, "depth": depth},
            book_sources,
        )

    async def fetch_minute_candles() -> Any:
        try:
            return await call_with_source(
                client,
                "invest_get_candles",
                {
                    "instrumentId": instrument_id,
                    "interval": "CANDLE_INTERVAL_1_MIN",
                    "to": utc_now_iso(),
                    "limit": 1500,
                },
                minute_sources,
            )
        except (MCPError, MarketError):
            return None

    async def fetch_daily_candles() -> Any:
        try:
            return await call_with_source(
                client,
                "invest_get_candles",
                {
                    "instrumentId": instrument_id,
                    "interval": "CANDLE_INTERVAL_DAY",
                    "to": utc_now_iso(),
                    "limit": 60,
                },
                daily_sources,
            )
        except (MCPError, MarketError):
            return None

    async def fetch_status() -> Any:
        try:
            return await call_with_source(
                client,
                "invest_get_trading_statuses",
                {"instrumentId": [instrument_id]},
                status_sources,
            )
        except MCPError as error:
            # Причину сохраняем: предупреждение должно называть её, а не молчать.
            return error

    book_raw, candles_1m_raw, candles_daily_raw, status_raw = await asyncio.gather(
        fetch_book(),
        fetch_minute_candles(),
        fetch_daily_candles(),
        fetch_status(),
    )
    # Журнал источников собираем в прежнем порядке: порядок не должен зависеть от того,
    # какой вызов ответил первым.
    sources.extend(book_sources)
    sources.extend(minute_sources)
    sources.extend(daily_sources)
    sources.extend(status_sources)

    book = normalize_orderbook(book_raw, depth=depth, price_currency=instrument.price_currency)
    # Разбор остаётся под защитой: брокер отдаёт `{"candles": []}` для неликвида и новых бумаг,
    # а `parse_candles` и `daily_stats` на таком ответе бросают MarketError. Раньше это давало
    # предупреждение, а не 503; вынос разбора из try вернул бы регресс (нашло ревью PR #56).
    try:
        candles_1m = tuple(parse_candles(candles_1m_raw, interval="1min")) if candles_1m_raw else ()
    except (MCPError, MarketError):
        candles_1m = ()
    if not candles_1m:
        warnings.append("Нет минутных свечей: вероятность исполнения не построена.")
    try:
        if not candles_daily_raw:
            raise MarketError("Нет дневных свечей")
        candles_daily = tuple(parse_candles(candles_daily_raw, interval="day")[:60])
        daily = daily_stats(candles_daily)
    except (MCPError, MarketError):
        candles_daily = ()
        daily = None
        warnings.append("Нет дневных свечей: проскальзывание остатка не оценено.")
    status_error = ""
    if isinstance(status_raw, MCPError):
        status_error = f": {status_raw}"
        status_raw = None
    if status_raw is not None:
        trading = parse_trading_status(status_raw)
    else:
        # Текст ошибки сохраняем: без него диагностика теряет причину (ревью PR #56).
        warnings.append(f"Торговый статус недоступен{status_error}. Заявка не блокируется.")
        trading = TradingStatus(status=None, limit_orders=None, market_orders=None, bestprice_orders=None)

    return MarketSnapshot(
        instrument=instrument,
        book=book,
        candles_1m=candles_1m,
        daily=daily,
        trading=trading,
        warnings=tuple(warnings),
        sources=tuple(sources),
    )
