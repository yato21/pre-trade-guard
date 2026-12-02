# START_MODULE_CONTRACT
#   PURPOSE: Нормализовать счётные данные MCP: портфель, маржу, риск-ставки, комиссию, сектор, события, профиль.
#   SCOPE: Разбор invest_get_portfolio, invest_get_broker_account_margin, invest_get_risk_rates,
#           invest_get_order_price, invest_get_asset, invest_get_brand, invest_get_dividends,
#           invest_get_bond_events, invest_get_user_info. Расчёт концентрации и ГО — в других модулях.
#   DEPENDS: M-MCP-CLIENT, M-MARKET-SNAPSHOT
#   LINKS: M-ACCOUNT-SNAPSHOT, V-M-ACCOUNT-SNAPSHOT
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   Position - позиция портфеля с Decimal-количеством и текущей ценой
#   QUALIFIED_CATEGORIES - категории риска клиента, которые проходят квалификацию
#   Portfolio - счёт и позиции
#   parse_portfolio - портфель MCP в Decimal
#   MarginMetrics - ликвидный портфель и начальная маржа
#   parse_margin - метрики маржи
#   RiskRate - ставка long и short для категории риска
#   parse_risk_rates - список ставок из ответа MCP
#   select_risk_rate - ставка по riskLevelCode клиента либо наибольшая long с estimated
#   OrderPrice - комиссия из invest_get_order_price
#   parse_order_price - комиссия из invest_get_order_price
#   parse_sector - сектор из invest_get_asset и invest_get_brand
#   DividendEvent - дивиденд с датой выплаты
#   parse_dividends - дивиденды целиком: даты, сумма, доходность, регулярность
#   BondEvent - событие облигации
#   parse_bond_events - события облигации, пустой список допустим
#   Profile - квалификационный статус и допустимые классы инструментов
#   parse_profile - профиль пользователя
#   SECTOR_CALLS_PER_POSITION - справочные вызовы сектора на одну позицию
#   SECTOR_CALLS_PER_POSITION_MAX - верхняя граница стоимости позиции (три метода статики, актив, бренд)
#   MONEY_TICKER_PREFIX - префикс тикера денежной позиции
#   MONEY_CLASS_CODES - режимы торгов денежных позиций
#   MONEY_TYPES - типы инструментов, которые брокер помечает как денежные
#   AccountSnapshot - полный счётный снимок
#   build_account_snapshot - собрать снимок из MCP
#   days_until - ближайшее событие в пределах горизонта в днях
#   nearest_dividend - ближайший будущий дивиденд
#   days_before - сколько дней осталось до даты
#   AccountError - счётные данные непригодны
# END_MODULE_MAP
"""Счётный снимок.

Правило то же, что в рыночном слое: MCP отдаёт Quotation, ядро считает в Decimal.
Отсутствие сектора, событий или риск-ставки не выдумывается: поле остаётся пустым,
а вызывающий код помечает соответствующий флаг estimated.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable, Mapping, Sequence

from app.checks.thresholds import DEFAULT_SECTOR_LOOKUP_LIMIT
from app.market.snapshot import STATIC_TOOLS, MarketError, instrument_tool, parse_quotation
from app.mcp.budget import InstrumentsBudgetExhausted
from app.mcp.client import MCPError, call_with_source
from app.scalars import ZERO

QUALIFIED_CATEGORIES = {
    "share": "share",
    "russian_shares": "share",
    "foreign_shares": "share",
    "bond": "bond",
    "russian_bonds": "bond",
    "foreign_bond": "bond",
    "structured_bonds": "bond",
    "structured_income_bonds": "bond",
}


class AccountError(RuntimeError):
    """Счётные данные непригодны: нет портфеля, битые числа, отсутствует счёт."""


# START_CONTRACT: Position
#   PURPOSE: Описать позицию портфеля в Decimal.
#   INPUTS: { instrument_uid: str, ticker: str, class_code: str, quantity: Decimal,
#             current_price: Decimal, instrument_type: str, blocked: bool }
#   OUTPUTS: { Position - позиция }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: Position
@dataclass(frozen=True)
class Position:
    instrument_uid: str
    ticker: str
    class_code: str
    quantity: Decimal
    current_price: Decimal
    instrument_type: str
    blocked: bool = False

    @property
    def value(self) -> Decimal:
        return self.quantity * self.current_price


# START_CONTRACT: Portfolio
#   PURPOSE: Держать счёт и позиции вместе с итогами по классам активов.
#   INPUTS: { account_id: str, positions: tuple[Position, ...] }
#   OUTPUTS: { Portfolio - портфель }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: Portfolio
@dataclass(frozen=True)
class Portfolio:
    account_id: str
    positions: tuple[Position, ...]
    # Стоимость портфеля по брокеру (`totalAmountPortfolio`): база доли бумаги и сектора.
    # Если поле не пришло, база считается как стоимость активов (C-039).
    total_value: Decimal | None = None

    def position_for(self, instrument_uid: str) -> Position | None:
        for position in self.positions:
            if position.instrument_uid == instrument_uid:
                return position
        return None

    @property
    def assets_value(self) -> Decimal:
        """Стоимость активов портфеля: сумма позиций. Запасной знаменатель доли (C-039)."""
        return sum((position.value for position in self.positions if position.value > 0), Decimal(0))

    def portfolio_base(self) -> tuple[Decimal, str]:
        """Стоимость портфеля для доли бумаги и источник этой стоимости.

        Покупка меняет состав портфеля (деньги → бумага), но не его стоимость, поэтому знаменатель
        один и до, и после сделки. Раньше базой была только сумма позиций: на счёте с деньгами
        маленькая заявка давала десятки процентов, а заявка больше портфеля — пятизначные.
        Брокер отдаёт `totalAmountPortfolio` — «портфель» в его терминах (C-039); если поля нет,
        база — сумма позиций, и это видно по источнику.
        """
        if self.total_value is not None and self.total_value > ZERO:
            return self.total_value, "broker"
        if self.assets_value > ZERO:
            return self.assets_value, "assets"
        return ZERO, "none"


# START_CONTRACT: parse_portfolio
#   PURPOSE: Разобрать портфель MCP: позиции, количества и текущие цены в Decimal.
#   INPUTS: { payload: Mapping - ответ invest_get_portfolio, account_id: str | None - ожидаемый счёт }
#   OUTPUTS: { Portfolio - портфель }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_portfolio
def parse_portfolio(payload: Mapping[str, Any], account_id: str | None = None) -> Portfolio:
    if not payload:
        raise AccountError("Пустой ответ портфеля")
    raw_positions = payload.get("positions") or []
    positions: list[Position] = []
    for raw in raw_positions:
        quantity = parse_quotation(raw.get("quantity", 0))
        price = parse_quotation(
            raw.get("currentPrice") or raw.get("averagePositionPrice") or raw.get("currentPriceNano") or 0
        )
        instrument_type = str(raw.get("instrumentType") or "share").lower()
        # Денежные позиции отсекаются тем же предикатом, что и в _share_positions: тип ответа,
        # валютный тикер и валютный режим торгов — признаки одной денежной позиции.
        if _is_money_position(
            str(raw.get("ticker") or ""), str(raw.get("classCode") or ""), instrument_type
        ):
            continue
        if not raw.get("ticker") and instrument_type == "share" and not raw.get("instrumentUid"):
            continue
        positions.append(
            Position(
                instrument_uid=str(
                    raw.get("instrumentUid")
                    or raw.get("uid")
                    or f"{raw.get('ticker') or ''}_{raw.get('classCode') or ''}"
                ),
                ticker=str(raw.get("ticker") or ""),
                class_code=str(raw.get("classCode") or ""),
                quantity=quantity,
                current_price=price,
                instrument_type=instrument_type,
                blocked=bool(raw.get("blocked", False)),
            )
        )
    resolved_account = str(payload.get("accountId") or account_id or "")
    if not resolved_account:
        raise AccountError("В ответе портфеля и в запросе нет accountId")
    total_raw = payload.get("totalAmountPortfolio")
    total_value = parse_quotation(total_raw) if isinstance(total_raw, Mapping) else None
    return Portfolio(
        account_id=resolved_account,
        positions=tuple(positions),
        total_value=total_value,
    )


# START_CONTRACT: MarginMetrics
#   PURPOSE: Хранить метрики маржи, по которым считается флаг margin.
#   INPUTS: { liquid_portfolio: Decimal, starting_margin: Decimal }
#   OUTPUTS: { MarginMetrics - метрики }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: MarginMetrics
@dataclass(frozen=True)
class MarginMetrics:
    liquid_portfolio: Decimal
    starting_margin: Decimal
    minimal_margin: Decimal = ZERO
    funds_sufficiency_level: Decimal | None = None
    amount_of_missing_funds: Decimal | None = None
    corrected_margin: Decimal | None = None

    def sufficiency_after(self, delta_margin: Decimal) -> Decimal | None:
        """Наша оценка покрытия: сколько раз ликвидная часть покрывает ГО после сделки.

        Это не уровень достаточности брокера: у него шкала `(портфель − мин. маржа) /
        (нач. маржа − мин. маржа)`. Оценка остаётся отдельной величиной и пороги внимания
        относятся к ней, а не к шкале брокера (C-031).
        """
        total = self.starting_margin + delta_margin
        if total <= ZERO:
            return None
        return self.liquid_portfolio / total

    @property
    def call_threshold_set(self) -> bool:
        """Задан ли порог требования о внесении средств: без минимальной маржи его нет."""
        return self.minimal_margin > ZERO

    def distance_to_call(self) -> Decimal | None:
        """Сколько рублей отделяет ликвидную часть от требования о внесении средств.

        Порог не задан — числа нет: иначе `liquid − 0` читалось бы как «до требования
        вся ликвидная часть», хотя требования брокер не устанавливал (песочница).
        """
        if not self.call_threshold_set:
            return None
        return self.liquid_portfolio - self.minimal_margin

    def level_after(self, delta_margin: Decimal) -> Decimal | None:
        """Уровень достаточности после сделки в шкале брокера.

        Формула документирована: `(портфель − мин. маржа) / (нач. маржа − мин. маржа)`.
        Вместо стоимости портфеля берём ликвидную часть — иной оценки портфеля в снимке
        счёта нет. ГО новой заявки добавляем к начальной марже; минимальную маржу оставляем
        неизменной, потому что минимальных ставок риска API не отдаёт, — это делает оценку
        консервативнее и помечается как оценка. Если начальная маржа нулевая (счёт без
        плеча, песочница), уровень не рассчитывается: отношение теряет смысл.
        """
        if self.starting_margin <= ZERO or not self.call_threshold_set:
            return None
        denominator = self.starting_margin + delta_margin - self.minimal_margin
        if denominator <= ZERO:
            return None
        return (self.liquid_portfolio - self.minimal_margin) / denominator


# START_CONTRACT: parse_margin
#   PURPOSE: Разобрать метрики маржи из invest_get_broker_account_margin.
#   INPUTS: { payload: Mapping - ответ MCP }
#   OUTPUTS: { MarginMetrics - метрики }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_margin
def parse_margin(payload: Mapping[str, Any]) -> MarginMetrics:
    if not payload:
        raise AccountError("Пустой ответ метрик маржи")
    def money(name: str) -> Decimal | None:
        raw = payload.get(name)
        return None if raw in (None, {}) else parse_quotation(raw)

    return MarginMetrics(
        liquid_portfolio=parse_quotation(payload.get("liquidPortfolio", 0)),
        starting_margin=parse_quotation(payload.get("startingMargin", 0)),
        minimal_margin=parse_quotation(payload.get("minimalMargin", 0)),
        funds_sufficiency_level=money("fundsSufficiencyLevel"),
        amount_of_missing_funds=money("amountOfMissingFunds"),
        corrected_margin=money("correctedMargin"),
    )


@dataclass(frozen=True)
class RiskRate:
    risk_level_code: str
    long_rate: Decimal
    short_rate: Decimal


# START_CONTRACT: parse_risk_rates
#   PURPOSE: Разобрать список риск-ставок по категориям риска.
#   INPUTS: { payload: Mapping - ответ invest_get_risk_rates }
#   OUTPUTS: { tuple[RiskRate, ...] - ставки }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_risk_rates
def parse_risk_rates(payload: Mapping[str, Any]) -> tuple[RiskRate, ...]:
    if isinstance(payload.get("instrumentRiskRates"), list):
        rates = []
        for entry in payload["instrumentRiskRates"]:
            longs = {
                str(item.get("riskLevelCode") or ""): parse_quotation(item.get("value"))
                for item in entry.get("longRiskRates") or []
            }
            shorts = {
                str(item.get("riskLevelCode") or ""): parse_quotation(item.get("value"))
                for item in entry.get("shortRiskRates") or []
            }
            for code, long_rate in longs.items():
                rates.append(RiskRate(risk_level_code=code, long_rate=long_rate, short_rate=shorts.get(code, long_rate)))
        return tuple(rates)

    raw_rates = payload.get("rates") or payload.get("instruments") or []
    rates = []
    for raw in raw_rates:
        long_rate = parse_quotation(raw.get("longRiskRate", raw.get("long", 0)))
        short_rate = parse_quotation(raw.get("shortRiskRate", raw.get("short", 0)))
        rates.append(
            RiskRate(
                risk_level_code=str(raw.get("riskLevelCode") or ""),
                long_rate=long_rate,
                short_rate=short_rate,
            )
        )
    return tuple(rates)


# START_CONTRACT: select_risk_rate
#   PURPOSE: Выбрать ставку по категории риска клиента; при пустой категории — наибольшую long с estimated.
#   INPUTS: { rates: Sequence[RiskRate], risk_level_code: str - категория клиента }
#   OUTPUTS: { tuple[RiskRate | None, bool] - ставка и признак оценки }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: select_risk_rate
def select_risk_rate(rates: Sequence[RiskRate], risk_level_code: str) -> tuple[RiskRate | None, bool]:
    if not rates:
        return None, True
    if risk_level_code:
        for rate in rates:
            if rate.risk_level_code == risk_level_code:
                return rate, False
    worst = max(rates, key=lambda rate: rate.long_rate)
    return worst, True


@dataclass(frozen=True)
class OrderPrice:
    commission: Decimal


# START_CONTRACT: parse_order_price
#   PURPOSE: Достать комиссию и, для облигаций, НКД из invest_get_order_price.
#   INPUTS: { payload: Mapping - ответ MCP }
#   OUTPUTS: { OrderPrice - комиссия и НКД }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_order_price
def parse_order_price(payload: Mapping[str, Any]) -> OrderPrice:
    if not payload:
        raise AccountError("Пустой ответ цены заявки")
    commission_raw = (
        payload.get("commission")
        or payload.get("executedCommission")
        or payload.get("executionCommission")
        or 0
    )
    return OrderPrice(commission=parse_quotation(commission_raw))


# START_CONTRACT: parse_sector
#   PURPOSE: Достать сектор бумаги из ответов invest_get_asset и invest_get_brand.
#   INPUTS: { asset: Mapping | None, brand: Mapping | None }
#   OUTPUTS: { str | None - сектор или None, если данных нет }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_sector
def parse_sector(asset: Mapping[str, Any] | None, brand: Mapping[str, Any] | None) -> str | None:
    for payload, key in ((brand, "brand"), (asset, "asset")):
        if not payload:
            continue
        nested = payload.get(key) if isinstance(payload.get(key), Mapping) else payload
        sector = nested.get("sector") or nested.get("sectorName")
        if sector:
            return str(sector)
    return None


@dataclass(frozen=True)
class DividendEvent:
    """Дивиденд целиком: даты решения и отсечки, сумма с валютой, доходность и регулярность."""

    payment_date: date | None
    net: Decimal | None
    last_buy_date: date | None = None
    record_date: date | None = None
    declared_date: date | None = None
    currency: str | None = None
    dividend_yield: Decimal | None = None
    regularity: str | None = None


# START_CONTRACT: parse_dividends
#   PURPOSE: Разобрать дивиденды по акции; пустой список — нормальный случай.
#   INPUTS: { payload: Mapping - ответ invest_get_dividends }
#   OUTPUTS: { tuple[DividendEvent, ...] - дивиденды }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_dividends
def parse_dividends(payload: Mapping[str, Any]) -> tuple[DividendEvent, ...]:
    events = []
    for raw in payload.get("dividends") or []:
        net_raw = raw.get("dividendNet") or raw.get("net")
        net = parse_quotation(net_raw) if net_raw not in (None, "", 0) else None
        currency = None
        if isinstance(net_raw, Mapping) and net_raw.get("currency"):
            currency = str(net_raw["currency"]).lower()
        yield_raw = raw.get("yieldValue")
        dividend_yield = None
        if isinstance(yield_raw, Mapping):
            dividend_yield = parse_quotation(yield_raw)
        elif yield_raw not in (None, "", 0):
            dividend_yield = parse_quotation({"value": yield_raw})
        events.append(
            DividendEvent(
                payment_date=_parse_date(raw.get("paymentDate") or raw.get("date")),
                net=net,
                last_buy_date=_parse_date(raw.get("lastBuyDate")),
                record_date=_parse_date(raw.get("recordDate")),
                declared_date=_parse_date(raw.get("declaredDate")),
                currency=currency,
                dividend_yield=dividend_yield,
                regularity=str(raw.get("regularity") or "") or None,
            )
        )
    return tuple(events)


@dataclass(frozen=True)
class BondEvent:
    kind: str
    at: date | None


# START_CONTRACT: parse_bond_events
#   PURPOSE: Разобрать события облигации; пустой список — нормальный случай.
#   INPUTS: { payload: Mapping - ответ invest_get_bond_events }
#   OUTPUTS: { tuple[BondEvent, ...] - события }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_bond_events
def parse_bond_events(payload: Mapping[str, Any]) -> tuple[BondEvent, ...]:
    raw_events = payload.get("events") or payload.get("bondEvents") or []
    return tuple(
        BondEvent(
            kind=str(raw.get("eventType") or raw.get("type") or "unknown"),
            at=_parse_date(raw.get("date") or raw.get("eventDate")),
        )
        for raw in raw_events
    )


@dataclass(frozen=True)
class Profile:
    qual_status: str | None
    qualified_for: tuple[str, ...]

    def may_trade(self, instrument_kind: str) -> bool:
        # Явный отказ API — стоп. Boolean False в песочнице не является таким отказом:
        # разрешённые категории всё равно приходят отдельным списком.
        if self.qual_status == "QUAL_STATUS_UNQUALIFIED":
            return False
        if self.qualified_for:
            allowed = {
                QUALIFIED_CATEGORIES[category]
                for category in self.qualified_for
                if category in QUALIFIED_CATEGORIES
            }
            return instrument_kind in allowed
        return self.qual_status == "QUAL_STATUS_QUALIFIED"


# START_CONTRACT: parse_profile
#   PURPOSE: Разобрать квалификационный статус и допустимые классы инструментов.
#   INPUTS: { payload: Mapping - ответ invest_get_user_info }
#   OUTPUTS: { Profile - профиль }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_profile
def parse_profile(payload: Mapping[str, Any]) -> Profile:
    status = payload.get("qualStatus") or payload.get("qualifiedStatus")
    allowed = payload.get("qualifiedForWorkWith") or payload.get("qualifiedFor") or []
    if status is True:
        normalized_status = "QUAL_STATUS_QUALIFIED"
    elif status is False:
        # В песочнице T-Invest qualStatus приходит boolean false, а не строкой.
        normalized_status = None
    else:
        normalized_status = str(status) if isinstance(status, str) and status else None
    return Profile(
        qual_status=normalized_status,
        qualified_for=tuple(str(item).lower() for item in allowed),
    )


# Три вызова на позицию: бумага, актив, бренд.
SECTOR_CALLS_PER_POSITION = 3
# Верхняя граница стоимости позиции: три метода статики плюс актив и бренд.
SECTOR_CALLS_PER_POSITION_MAX = 5

# Денежные позиции: брокер не всегда отдаёт тип инструмента, поэтому признаков три:
# тип из ответа, валютный тикер и валютный режим торгов.
MONEY_TICKER_PREFIX = "RUB"
MONEY_CLASS_CODES = frozenset({"CETS", "RUB", "CURRENCY"})
MONEY_TYPES = frozenset({"currency", "money"})


# START_CONTRACT: _is_money_position
#   PURPOSE: Отличить денежную позицию от бумажной: тип инструмента, тикер валюты или режим торгов.
#   INPUTS: { ticker: str - тикер позиции, class_code: str - режим торгов,
#             instrument_type: str - тип из ответа, если он есть }
#   OUTPUTS: { bool - денежная ли позиция }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _is_money_position
def _is_money_position(ticker: str, class_code: str, instrument_type: str = "") -> bool:
    """Денежная позиция: тип из ответа, тикер валюты или режим торгов валюты."""
    return (
        instrument_type.lower() in MONEY_TYPES
        or ticker.upper().startswith(MONEY_TICKER_PREFIX)
        or class_code.upper() in MONEY_CLASS_CODES
    )


# START_CONTRACT: _share_positions
#   PURPOSE: Оставить бумажные позиции: валюта и прочее в расчёт доли сектора не идут.
#   INPUTS: { portfolio: Portfolio - портфель счёта }
#   OUTPUTS: { tuple[Position, ...] - бумажные позиции }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _share_positions
def _share_positions(portfolio: Portfolio) -> tuple[Position, ...]:
    """Бумажные позиции портфеля: денежные исключены."""
    return tuple(
        position
        for position in portfolio.positions
        if not _is_money_position(position.ticker, position.class_code, position.instrument_type)
    )


# START_CONTRACT: _sector_from_asset
#   PURPOSE: Узнать сектор бумаги по assetUid: актив → бренд → поле сектора.
#   INPUTS: { client: MCPClient - клиент, asset_uid: str - идентификатор актива, sources: list - журнал }
#   OUTPUTS: { str | None - сектор или None, если справочник не ответил }
#   SIDE_EFFECTS: [сетевые вызовы MCP, кешируются на час]
# END_CONTRACT: _sector_from_asset
async def _sector_from_asset(
    client: Any,
    asset_uid: str,
    sources: list[Mapping[str, Any]],
) -> str | None:
    """Сектор по идентификатору актива: используется и в снимке счёта, и в справочной цепочке."""
    if not asset_uid:
        return None
    asset = await _call(client, "invest_get_asset", {"id": asset_uid}, sources, required=False)
    nested = asset.get("asset") if isinstance(asset.get("asset"), Mapping) else asset
    brand_uid = str(((nested or {}).get("brand") or {}).get("uid") or "")
    brand_payload = (
        await _call(client, "invest_get_brand", {"id": brand_uid}, sources, required=False)
        if brand_uid
        else {}
    )
    return parse_sector(asset, brand_payload)


# START_CONTRACT: _sector_for
#   PURPOSE: Узнать сектор бумаги справочной цепочкой: бумага → актив → бренд → сектор.
#   INPUTS: { client: MCPClient - клиент, ticker: str, class_code: str, sources: list - журнал }
#   OUTPUTS: { str | None - сектор или None, если справочник не ответил }
#   SIDE_EFFECTS: [сетевые вызовы MCP, кешируются на час]
# END_CONTRACT: _sector_for
async def _sector_for(
    client: Any,
    ticker: str,
    class_code: str,
    sources: list[Mapping[str, Any]],
) -> str | None:
    """Сектор бумаги: справочные данные, доступные вне торговой сессии.

    Инструмент выбирается по классу бумаги: облигация и фонд не находятся через
    `invest_get_share`, из-за чего полнота секторов ломалась на живом счёте, где есть
    и акции, и фонд, и облигации (замер 30.11: 7 позиций, цепочка проходила не для всех).
    """
    order = [instrument_tool(class_code)]
    order += [tool for tool in STATIC_TOOLS if tool != order[0]]
    share: Mapping[str, Any] = {}
    for tool in order:
        try:
            share = await _call(
                client,
                tool,
                {
                    "instrumentId": ticker,
                    "idType": "INSTRUMENT_ID_TYPE_TICKER",
                    "classCode": class_code,
                    "responseView": ["IDENTIFIERS"],
                },
                sources,
                required=False,
            )
        except MarketError:
            # Необязательный справочник не вправе ломать проверку: пробуем следующий класс.
            continue
        if share:
            break
    instrument = share.get("instrument") if isinstance(share.get("instrument"), Mapping) else share
    return await _sector_from_asset(client, str((instrument or {}).get("assetUid") or ""), sources)


# START_CONTRACT: _collect_sector_totals
#   PURPOSE: Собрать суммы стоимости бумажных позиций по секторам в пределах предела вызовов.
#   INPUTS: { client: MCPClient, portfolio: Portfolio, sources: list, limit: int - предел вызовов }
#   OUTPUTS: { tuple[dict[str, Decimal], bool] - суммы по секторам и полнота данных }
#   SIDE_EFFECTS: [сетевые вызовы MCP, кешируются на час]
# END_CONTRACT: _collect_sector_totals
async def _collect_sector_totals(
    client: Any,
    portfolio: Portfolio,
    sources: list[Mapping[str, Any]],
    limit: int,
) -> tuple[dict[str, Decimal], bool]:
    """Суммы стоимости бумажных позиций по секторам: три вызова на позицию, не больше предела.

    Позиции обрабатываются параллельно (не больше четырёх одновременно): справочная цепочка
    «бумага → актив → бренд» — самый длинный полюс холодной проверки, а позиции друг от друга
    не зависят. Журнал источников собирается в порядке позиций, а не в порядке ответов.
    """
    positions = _share_positions(portfolio)
    budget = max(0, limit)
    # Справочная цепочка позиции может стоить до пяти вызовов: до трёх методов статики
    # (акция, облигация, фонд) плюс актив и бренд. Считаем по факту, иначе потолок
    # «60 вызовов» на деле превращался в сотню и упирался в бюджет брокера.
    affordable = min(len(positions), budget // SECTOR_CALLS_PER_POSITION_MAX)
    complete = affordable == len(positions)

    semaphore = asyncio.Semaphore(4)

    async def resolve(index: int, position: Position) -> tuple[int, Position, str | None, list[Mapping[str, Any]]]:
        async with semaphore:
            bucket: list[Mapping[str, Any]] = []
            sector = await _sector_for(client, position.ticker, position.class_code, bucket)
            return index, position, sector, bucket

    results = await asyncio.gather(
        *(resolve(index, position) for index, position in enumerate(positions[:affordable]))
    )

    totals: dict[str, Decimal] = {}
    for _index, position, sector, bucket in sorted(results, key=lambda item: item[0]):
        sources.extend(bucket)
        if sector is None:
            complete = False
            continue
        totals[sector] = totals.get(sector, Decimal(0)) + position.value
    return totals, complete


# START_CONTRACT: AccountSnapshot
#   PURPOSE: Полный счётный снимок: портфель, маржа, ставка риска, секторы и события.
#   INPUTS: { portfolio: Portfolio, margin: MarginMetrics, risk_rate: RiskRate | None,
#             risk_rate_estimated: bool, sector: str | None, sector_totals: Mapping[str, Decimal],
#             sectors_complete: bool, dividends: tuple, dividends_checked: bool,
#             bond_events: tuple, profile: Profile, order_price: OrderPrice,
#             warnings: tuple[str, ...] }
#   OUTPUTS: { AccountSnapshot - снимок счёта }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: AccountSnapshot
@dataclass(frozen=True)
class AccountSnapshot:
    portfolio: Portfolio
    margin: MarginMetrics
    risk_rate: RiskRate | None
    risk_rate_estimated: bool
    order_price: OrderPrice
    sector: str | None
    sector_totals: Mapping[str, Decimal]
    sectors_complete: bool
    dividends: tuple[DividendEvent, ...]
    dividends_checked: bool
    bond_events: tuple[BondEvent, ...]
    profile: Profile
    warnings: tuple[str, ...] = field(default_factory=tuple)
    sources: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)


# START_CONTRACT: build_account_snapshot
#   PURPOSE: Собрать счётный снимок из MCP: портфель, маржа, ставка, комиссия, сектор, календарь, профиль.
#   INPUTS: { client: MCPClient, account_id: str, ticker: str, class_code: str, instrument_uid: str,
#             direction: str, quantity: int, price: Decimal, risk_level_code: str }
#   OUTPUTS: { AccountSnapshot - снимок с предупреждениями }
#   SIDE_EFFECTS: [сетевые вызовы MCP через клиент]
# END_CONTRACT: build_account_snapshot
async def build_account_snapshot(
    client: Any,
    *,
    account_id: str,
    ticker: str,
    class_code: str,
    instrument_uid: str,
    direction: str,
    quantity: int,
    price: Decimal,
    risk_level_code: str = "",
    asset_uid: str = "",
    sector_lookup_limit: int = DEFAULT_SECTOR_LOOKUP_LIMIT,
) -> AccountSnapshot:
    warnings: list[str] = []
    sources: list[Mapping[str, Any]] = []
    instrument_id = instrument_uid or f"{ticker}_{class_code}"

    # Независимые обращения к брокеру идут параллельно: портфель, маржа, ставки риска, цена
    # заявки, сектор бумаги, дивиденды и события облигаций друг от друга не зависят, а
    # последовательно они складывались в сумму задержек (холодная проверка выходила за цель
    # 1,5 с). У каждого свой журнал источников, чтобы порядок в ответе не зависел от гонки.
    portfolio_sources: list[Mapping[str, Any]] = []
    margin_sources: list[Mapping[str, Any]] = []
    rates_sources: list[Mapping[str, Any]] = []
    price_sources: list[Mapping[str, Any]] = []
    sector_sources: list[Mapping[str, Any]] = []
    dividends_sources: list[Mapping[str, Any]] = []
    bond_sources: list[Mapping[str, Any]] = []

    async def fetch_portfolio() -> Any:
        return await _call(
            client,
            "invest_get_portfolio",
            {"accountId": account_id, "responseView": ["FULL"]},
            portfolio_sources,
        )

    async def fetch_margin() -> Any:
        return await _call(
            client, "invest_get_broker_account_margin", {"accountId": account_id}, margin_sources
        )

    async def fetch_rates() -> Any:
        return await _call(
            client, "invest_get_risk_rates", {"instrumentId": [instrument_id]}, rates_sources
        )

    async def fetch_order_price() -> Any:
        return await _call(
            client,
            "invest_get_order_price",
            {
                "accountId": account_id,
                "instrumentId": instrument_id,
                "direction": "ORDER_DIRECTION_BUY" if direction == "buy" else "ORDER_DIRECTION_SELL",
                "quantity": quantity,
                "price": {"value": str(price)},
            },
            price_sources,
        )

    async def fetch_sector() -> str | None:
        return await _sector_from_asset(client, asset_uid, sector_sources)

    async def fetch_dividends() -> Any:
        return await _call(
            client,
            "invest_get_share_dividends",
            {"instrumentId": instrument_id},
            dividends_sources,
            required=False,
        )

    async def fetch_bond_events() -> Any:
        return await _call(
            client,
            "invest_get_bond_events",
            {"instrumentId": instrument_id},
            bond_sources,
            required=False,
        )

    (
        portfolio_payload,
        margin_payload,
        rates_payload,
        price_payload,
        sector,
        dividends_payload,
        bond_payload,
    ) = await asyncio.gather(
        fetch_portfolio(),
        fetch_margin(),
        fetch_rates(),
        fetch_order_price(),
        fetch_sector(),
        fetch_dividends(),
        fetch_bond_events(),
    )
    # Журнал источников собираем в прежнем порядке, а не в порядке ответов брокера.
    for bucket in (
        portfolio_sources,
        margin_sources,
        rates_sources,
        price_sources,
        sector_sources,
        dividends_sources,
        bond_sources,
    ):
        sources.extend(bucket)

    portfolio = parse_portfolio(portfolio_payload, account_id=account_id)
    margin = parse_margin(margin_payload)

    rates = parse_risk_rates(rates_payload)
    risk_rate, estimated = select_risk_rate(rates, risk_level_code)
    if risk_rate is None:
        warnings.append("Риск-ставки недоступны: маржа новой позиции не оценена.")
    elif estimated:
        warnings.append(
            "Категория риска клиента не определена: запас и достаточность — оценка по наибольшей ставке long."
        )

    order_price = parse_order_price(price_payload)

    sector_totals, sectors_complete = await _collect_sector_totals(
        client, portfolio, sources, sector_lookup_limit
    )
    if sector is None:
        warnings.append("Сектор бумаги не получен: доля сектора не рассчитана.")
    elif not sectors_complete and sector_totals:
        warnings.append("Секторы части позиций не получены: доля сектора не рассчитана.")

    dividends = parse_dividends(dividends_payload)
    # Пустой ответ означает отказ инструмента, а не отсутствие дивидендов: это разные вещи.
    dividends_checked = bool(dividends_payload)
    bond_events = parse_bond_events(bond_payload)
    profile = parse_profile(await _call(client, "invest_get_user_info", {}, sources, required=False))

    return AccountSnapshot(
        portfolio=portfolio,
        margin=margin,
        risk_rate=risk_rate,
        risk_rate_estimated=estimated,
        order_price=order_price,
        sector=sector,
        sector_totals=sector_totals,
        sectors_complete=sectors_complete,
        dividends=dividends,
        dividends_checked=dividends_checked,
        bond_events=bond_events,
        profile=profile,
        warnings=tuple(warnings),
        sources=tuple(sources),
    )


async def _call(
    client: Any,
    tool: str,
    arguments: Mapping[str, Any],
    sources: list[Mapping[str, Any]],
    *,
    required: bool = True,
) -> dict[str, Any]:
    try:
        return await call_with_source(client, tool, arguments, sources)
    except MCPError:
        if required:
            raise
        return {}
    except MarketError:
        raise
    except InstrumentsBudgetExhausted:
        # Исчерпанный бюджет — не «счёт не найден»: клиент обязан получить 429 с задержкой,
        # а не 404, по которому он пойдёт выбирать другой счёт (замер 30.11.2026).
        raise
    except Exception as error:  # noqa: BLE001 - деградация MCP превращается в пустой ответ или отказ
        if required:
            raise AccountError(f"{tool}: {error}") from error
        return {}


def _parse_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None


def days_until(events: Iterable[date | None], today: date, horizon_days: int = 5) -> int | None:
    """Ближайшее событие в пределах горизонта; None, если событий нет."""
    nearest: int | None = None
    for event_date in events:
        if event_date is None:
            continue
        delta = (event_date - today).days
        if 0 <= delta <= horizon_days and (nearest is None or delta < nearest):
            nearest = delta
    return nearest


# START_CONTRACT: nearest_dividend
#   PURPOSE: Выбрать ближайший будущий дивиденд: решение принимается по последнему дню покупки,
#     затем по отсечке и дате выплаты.
#   INPUTS: { dividends: Sequence[DividendEvent] - разобранные дивиденды, today: date - дата проверки }
#   OUTPUTS: { DividendEvent | None - ближайший будущий дивиденд или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: nearest_dividend
def nearest_dividend(
    dividends: Sequence[DividendEvent], today: date
) -> DividendEvent | None:
    """Ближайший будущий дивиденд: решение принимается по последнему дню покупки."""
    upcoming = []
    for event in dividends:
        key = event.last_buy_date or event.record_date or event.payment_date
        if key is not None and key >= today:
            upcoming.append((key, event))
    if not upcoming:
        return None
    upcoming.sort(key=lambda pair: pair[0])
    return upcoming[0][1]


# START_CONTRACT: days_before
#   PURPOSE: Сколько дней осталось до даты: отрицательное значение означает прошедшую дату.
#   INPUTS: { target: date | None - дата, today: date - дата проверки }
#   OUTPUTS: { int | None - дней до даты или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: days_before
def days_before(target: date | None, today: date) -> int | None:
    """Сколько дней осталось до даты: отрицательное значение означает прошедшую дату."""
    if target is None:
        return None
    return (target - today).days
