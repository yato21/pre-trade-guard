# START_MODULE_CONTRACT
#   PURPOSE: Контракт POST /check в pydantic: строгий разбор запроса и сериализация ответа.
#   SCOPE: Только формы данных и правила валидации. Расчёты, обращение к MCP и тексты флагов — вне модуля.
#   DEPENDS: none
#   LINKS: M-CHECK-API, V-M-CHECK-API
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   Money - денежная величина строкой, не более четырёх знаков
#   Direction - направление заявки buy или sell
#   OrderType - тип заявки limit, market или bestprice
#   Severity - степень флага ok, info или warning
#   ThresholdsView - пороги проверок в ответе (значения из Thresholds)
#   FlagId - идентификатор флага из пяти обязательных
#   ErrorCode - коды конверта ошибок из спеки
#   FLAG_IDS - порядок обязательных флагов в ответе
#   ContractModel - строгая база моделей контракта
#   InstrumentRef - способ идентификации инструмента: пара ticker/classCode или instrumentUid
#   CheckRequest - разобранная заявка с проверками типа заявки
#   SourceRecord - запись журнала фактических вызовов MCP
#   InstrumentInfo - статика инструмента в ответе
#   OrderEcho - эхо нормализованной заявки
#   BookView - снимок стакана в ответе
#   AsIsExecution - исполнение как есть
#   IsExecution - декомпозиция implementation shortfall
#   Execution - пара asIs и is
#   Alternative - альтернативная цена с вероятностью исполнения
#   Flag - флаг проверки с числами и источниками
#   NarrativeResponse - ответ отдельного запроса за текстом карточки
#   NarrativeSource - источник текста с признаком отказа инструмента
#   InvestigationFact - доказательство расследования с аргументами и описанием
#   InvestigationResponse - ответ расследования: аномалии, факты, текст и деградация
#   CheckResponse - полный ответ контракта
#   validate_price_for_order_type - правило цены для проверки и отправки
#   AnomalyRecord - аномалия заявки: вид, важность, значения и окно
#   DividendRecord - ближайший дивиденд фактами: даты, сумма, доходность, дни
#   JournalEventRequest - событие журнала от клиента
#   JournalEventResponse - ответ на запись события журнала
#   DividendFacts - дивидендный блок: проверено ли и что найдено
#   format_money - деньги в строку с округлением half-up на границе сериализации
#   format_bps - базисные пункты в число с двумя знаками
# END_MODULE_MAP
"""Модели контракта /check.

Строгий режим: число вместо строки в цене, лишнее поле или строка вместо целого отклоняются
валидацией, а не приводятся молча. Деньги и цены ходят строками, чтобы не терять точность.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Money = Annotated[str, StringConstraints(pattern=r"^-?\d+(\.\d{1,4})?$")]
Direction = Literal["buy", "sell"]
OrderType = Literal["limit", "market", "bestprice"]
Severity = Literal["ok", "info", "warning"]
FlagId = Literal["slippage", "concentration", "margin", "costs", "eligibility"]
ErrorCode = Literal[
    "INVALID_REQUEST",
    "UNSUPPORTED_INSTRUMENT_CLASS",
    "INSTRUMENT_NOT_FOUND",
    "ACCOUNT_NOT_FOUND",
    "QUALIFICATION_RESTRICTED",
    "PRICE_OUT_OF_BOUNDS",
    "ORDER_REJECTED",
    "INSTRUMENT_NOT_TRADABLE",
    "INSTRUMENTS_BUDGET_EXHAUSTED",
    "MCP_TIMEOUT",
    "MCP_UNAVAILABLE",
    "INTERNAL",
]

FLAG_IDS: tuple[str, ...] = get_args(FlagId)


class ContractModel(BaseModel):
    """Общая база: strict, запрет лишних полей, приём по именам полей и по alias."""

    model_config = ConfigDict(strict=True, extra="forbid", populate_by_name=True)


# START_CONTRACT: validate_price_for_order_type
#   PURPOSE: Одно правило цены для проверки и отправки: лимит требует цену, остальные запрещают.
#   INPUTS: { order_type: str - тип заявки, price: str | None - цена }
#   OUTPUTS: { None - правило соблюдено }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: validate_price_for_order_type
def validate_price_for_order_type(order_type: str, price: str | None) -> None:
    """Лимит требует цену, маркет и бестпрайс её запрещают: правило живёт в одном месте."""
    if order_type == "limit":
        if price is None:
            raise ValueError("price обязательна при orderType=limit")
    elif price is not None:
        raise ValueError("price запрещена при orderType=market и orderType=bestprice")


# START_CONTRACT: InstrumentRef
#   PURPOSE: Описать инструмент ровно одним способом: пара ticker/classCode либо instrumentUid.
#   INPUTS: { ticker: str | None, class_code: str | None, instrument_uid: str | None }
#   OUTPUTS: { InstrumentRef - проверенная ссылка на инструмент }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: InstrumentRef
class InstrumentRef(ContractModel):
    ticker: str | None = Field(default=None, min_length=1)
    class_code: str | None = Field(default=None, alias="classCode", min_length=1)
    instrument_uid: str | None = Field(default=None, alias="instrumentUid", min_length=1)

    @model_validator(mode="after")
    def _exactly_one_method(self) -> "InstrumentRef":
        by_pair = self.ticker is not None or self.class_code is not None
        by_uid = self.instrument_uid is not None
        if by_pair and by_uid:
            raise ValueError("instrument: укажите либо ticker и classCode, либо instrumentUid, но не оба")
        if not by_pair and not by_uid:
            raise ValueError("instrument: нужен ticker и classCode либо instrumentUid")
        if by_pair and (self.ticker is None or self.class_code is None):
            raise ValueError("instrument: ticker и classCode задаются вместе")
        return self


# START_CONTRACT: CheckRequest
#   PURPOSE: Разобрать заявку и отклонить несовместимые сочетания полей.
#   INPUTS: { accountId: str, instrument: InstrumentRef, direction: Direction, quantity: int,
#             orderType: OrderType, price: Money | None, depth: int, horizonMinutes: int }
#   OUTPUTS: { CheckRequest - нормализованная заявка }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: CheckRequest
class CheckRequest(ContractModel):
    account_id: str = Field(alias="accountId", min_length=1)
    instrument: InstrumentRef
    direction: Direction
    quantity: int = Field(gt=0)
    order_type: OrderType = Field(alias="orderType")
    price: Money | None = None
    depth: int = Field(default=50, ge=1, le=50)
    horizon_minutes: int = Field(default=5, alias="horizonMinutes", ge=1, le=60)

    @model_validator(mode="after")
    def _price_matches_order_type(self) -> "CheckRequest":
        validate_price_for_order_type(self.order_type, self.price)
        return self


class SourceRecord(ContractModel):
    tool: str = Field(min_length=1)
    at: str
    cached: bool


class InstrumentInfo(ContractModel):
    ticker: str = Field(min_length=1)
    class_code: str = Field(alias="classCode", min_length=1)
    instrument_uid: str = Field(alias="instrumentUid", min_length=1)
    lot_size: int = Field(alias="lotSize", ge=1)
    tick_size: Money = Field(alias="tickSize")
    price_currency: str = Field(alias="priceCurrency", min_length=1)


class OrderEcho(ContractModel):
    direction: Direction
    quantity: int = Field(ge=1)
    order_type: OrderType = Field(alias="orderType")
    price: Money | None = None


class BookView(ContractModel):
    best_bid: Money = Field(alias="bestBid")
    best_ask: Money = Field(alias="bestAsk")
    mid: Money
    spread_bps: float = Field(alias="spreadBps")
    bid_levels: int = Field(alias="bidLevels", ge=0)
    ask_levels: int = Field(alias="askLevels", ge=0)
    limit_up: Money | None = Field(default=None, alias="limitUp")
    limit_down: Money | None = Field(default=None, alias="limitDown")
    estimated: bool


class ThresholdsView(ContractModel):
    """Пороги проверок в ответе: интерфейс показывает их рядом со значениями, а не зашивает.

    Источник — `Thresholds` (конфигурация): ответ лишь отражает те же числа, что применяют
    проверки, поэтому карточка не угадывает пороги и не расходится с бэкендом (C-032).
    """

    share_warning: float = Field(alias="shareWarning")
    share_info: float = Field(alias="shareInfo")
    sector_warning: float = Field(alias="sectorWarning")
    sector_info: float = Field(alias="sectorInfo")
    margin_warning: float = Field(alias="marginWarning")
    margin_info: float = Field(alias="marginInfo")
    slippage_info: float = Field(alias="slippageInfo")
    slippage_warning: float = Field(alias="slippageWarning")
    costs_info: float = Field(alias="costsInfo")
    costs_warning: float = Field(alias="costsWarning")
    event_horizon_days: int = Field(alias="eventHorizonDays", ge=0)


class AsIsExecution(ContractModel):
    vwap: Money
    slippage_bps: float = Field(alias="slippageBps")
    worst_price: Money = Field(alias="worstPrice")
    filled_lots: int = Field(alias="filledLots", ge=0)
    coverage: float = Field(ge=0, le=1)
    impact_extra_bps: float = Field(alias="impactExtraBps")
    impact_extra_range_bps: list[float] | None = Field(
        default=None, alias="impactExtraRangeBps", min_length=2, max_length=2
    )
    estimated: bool
    # Судьба заявки машинно: «полностью», «частично», «в очереди», «не исполнена», плюс остаток.
    status: Literal["full", "partial", "queued"]
    remaining_lots: int = Field(alias="remainingLots", ge=0)


class IsExecution(ContractModel):
    total_bps: float = Field(alias="totalBps")
    delay_bps: float = Field(alias="delayBps")
    impact_bps: float = Field(alias="impactBps")
    opportunity_bps: float = Field(alias="opportunityBps")
    fees_bps: float = Field(alias="feesBps")
    timing_bps: float = Field(alias="timingBps")
    total_rub: Money = Field(alias="totalRub")


class Execution(ContractModel):
    # Сумма, которая спишется по заявке: исполненная часть плюс издержки. Оценка — если цена
    # не фиксирована (рыночная заявка) или проход по стакану деградировал.
    order_value_rub: Money = Field(alias="orderValueRub")
    order_value_estimated: bool = Field(alias="orderValueEstimated")
    as_is: AsIsExecution = Field(alias="asIs")
    is_: IsExecution = Field(alias="is")


class Alternative(ContractModel):
    price: Money
    expected_fill_probability: float = Field(alias="expectedFillProbability", ge=0, le=1)
    expected_cost_bps: float = Field(alias="expectedCostBps")
    # При нулевом исполнении сравнение не отдаётся: поле остаётся в контракте, но со значением null.
    delta_vs_as_is_bps: float | None = Field(alias="deltaVsAsIsBps")
    horizon_minutes: int = Field(alias="horizonMinutes", ge=1, le=60)
    grid_size: int = Field(alias="gridSize", ge=0)
    estimated: bool
    queue_ahead_lots: float = Field(alias="queueAheadLots", ge=0)
    volume_to_price_lots: float = Field(alias="volumeToPriceLots", ge=0)
    depth_truncated: bool = Field(alias="depthTruncated")


class Flag(ContractModel):
    id: FlagId
    severity: Severity
    values: dict[str, float]
    message: str | None = Field(default=None, min_length=1)
    sources: list[SourceRecord] = Field(min_length=1)
    estimated: bool


class JournalEventRequest(ContractModel):
    """Событие журнала от клиента: только шаги интерфейса, без формульного начала."""

    # Серверные шаги пишет сервер: клиент присылает только то, что знает он сам.
    step: Literal["alternative_applied", "status_seen"]
    action: str = Field(min_length=1, max_length=120, pattern=r"^[^=+\-@\t\r\n].*$")
    before: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    after: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    event_id: str | None = Field(alias="eventId", default=None, max_length=100)


class JournalEventResponse(ContractModel):
    """Ответ на запись события: записали ли и в какую сессию."""

    recorded: bool
    session_id: str = Field(alias="sessionId")
    seq: int | None = None
    # Машинный код, как в остальном API: disabled, duplicate, too_large, failed.
    reason: str | None = None


class DividendRecord(ContractModel):
    """Ближайший дивиденд фактами: даты, сумма на акцию, доходность и дни до дат."""

    last_buy_date: str | None = Field(alias="lastBuyDate", default=None)
    record_date: str | None = Field(alias="recordDate", default=None)
    payment_date: str | None = Field(alias="paymentDate", default=None)
    declared_date: str | None = Field(alias="declaredDate", default=None)
    amount_per_share: str | None = Field(alias="amountPerShare", default=None)
    currency: str | None = None
    yield_percent: str | None = Field(alias="yieldPercent", default=None)
    regularity: str | None = None
    days_to_last_buy: int | None = Field(alias="daysToLastBuy", default=None)
    days_to_record: int | None = Field(alias="daysToRecord", default=None)
    days_to_payment: int | None = Field(alias="daysToPayment", default=None)
    estimated: bool = False


class DividendFacts(ContractModel):
    """Дивидендный блок: проверяли ли данные и что нашли."""

    checked: bool
    nearest: DividendRecord | None = None


class InvestigationFact(ContractModel):
    """Доказательство из расследования: инструмент, время, аргументы и краткое описание."""

    tool: str = Field(min_length=1)
    at: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    summary: str = Field(min_length=1)


class InvestigationResponse(ContractModel):
    """Ответ расследования аномалии: аномалии, доказательства, объяснение и деградация."""

    contract_version: Literal[1] = Field(alias="contractVersion")
    request_id: str = Field(alias="requestId", min_length=1)
    anomalies: list[AnomalyRecord]
    facts: list[InvestigationFact]
    text: str
    degraded: bool
    reason: str | None = None
    sources: list[NarrativeSource]
    ttft_ms: float | None = Field(alias="ttftMs", default=None, ge=0)
    elapsed_ms: float | None = Field(alias="elapsedMs", default=None, ge=0)


class NarrativeSource(ContractModel):
    """Источник текста карточки: тот же вызов, но с признаком отказа."""

    tool: str = Field(min_length=1)
    at: str
    cached: bool
    error: bool = False


class NarrativeResponse(ContractModel):
    contract_version: Literal[1] = Field(alias="contractVersion")
    request_id: str = Field(alias="requestId", min_length=1)
    text: str = Field(min_length=1)
    degraded: bool
    reason: str | None = None
    sources: list[NarrativeSource]
    ttft_ms: float | None = Field(alias="ttftMs", default=None, ge=0)
    elapsed_ms: float | None = Field(alias="elapsedMs", default=None, ge=0)


class AnomalyRecord(ContractModel):
    """Аномалия заявки: вид, важность и два числа, которые её объясняют."""

    kind: Literal["spread_skew", "price_move", "near_event", "concentration"]
    severity: Literal["info", "warning", "critical"]
    message: str = Field(min_length=1)
    actual: float
    threshold: float
    window: str = Field(min_length=1)


class CheckResponse(ContractModel):
    contract_version: Literal[1] = Field(alias="contractVersion")
    request_id: str = Field(alias="requestId", min_length=1)
    latency_ms: int = Field(alias="latencyMs", ge=0)
    snapshot_at: str = Field(alias="snapshotAt", min_length=1)
    instrument: InstrumentInfo
    order: OrderEcho
    book: BookView
    execution: Execution
    alternative: Alternative | None = Field(alias="alternative")
    thresholds: ThresholdsView
    flags: list[Flag] = Field(min_length=5, max_length=5)
    sources: list[SourceRecord]
    warnings: list[str]
    anomalies: list[AnomalyRecord] = Field(default_factory=list)
    dividends: DividendFacts = Field(default_factory=lambda: DividendFacts(checked=False))

    @model_validator(mode="after")
    def _five_distinct_flags(self) -> "CheckResponse":
        ids = [flag.id for flag in self.flags]
        missing = [flag_id for flag_id in FLAG_IDS if flag_id not in ids]
        if missing:
            raise ValueError(f"flags: отсутствуют обязательные флаги {missing}")
        if len(set(ids)) != len(ids):
            raise ValueError("flags: идентификаторы флагов не должны повторяться")
        return self


# START_CONTRACT: format_money
#   PURPOSE: Перевести Decimal в строку контракта: не более четырёх знаков, half-up, без хвостовых нулей.
#   INPUTS: { value: Decimal - денежная величина }
#   OUTPUTS: { str - строка вида 300.1 или 27.37 }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: format_money
def format_money(value: Decimal) -> str:
    quantized = value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    text = format(quantized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


# START_CONTRACT: format_bps
#   PURPOSE: Перевести Decimal в базисные пункты с двумя знаками для JSON-числа.
#   INPUTS: { value: Decimal - значение в б.п. }
#   OUTPUTS: { float - округлённое до 0.01 значение }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: format_bps
def format_bps(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
