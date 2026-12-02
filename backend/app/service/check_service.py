# START_MODULE_CONTRACT
#   PURPOSE: Оркестрировать /check: профиль и квалификация, параллельные снимки, расчёты, сборка ответа.
#   SCOPE: Порядок вызовов, общий таймаут, деградации в warnings, сборка CheckResponse.
#           Формулы живут в M-WALK-THE-BOOK, M-IS-DECOMPOSITION, M-EXECUTION-ALTERNATIVES, M-PRETRADE-CHECKS.
#   DEPENDS: M-MCP-CLIENT, M-MARKET-SNAPSHOT, M-ACCOUNT-SNAPSHOT, M-WALK-THE-BOOK, M-IS-DECOMPOSITION,
#            M-EXECUTION-ALTERNATIVES, M-PRETRADE-CHECKS, M-PRICE-VALIDATION
#   LINKS: M-CHECK-SERVICE, V-M-CHECK-SERVICE
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   check_fingerprint - отпечаток заявки для сверки кэша проверок
#   MarginAssessment - маржинальные величины заявки: ГО, покрытие, уровень и расстояние до требования
#   CheckService - сервис проверки заявки с внедряемыми клиентом, порогами и часами
#   CheckService.check - собрать ответ контракта или бросить ApiError
#   CheckService.narrative - собрать текст карточки поверх посчитанных чисел
#   CheckService.investigate - расследовать аномалию заявки через инструменты MCP
#   require_qualification - квалификационный шлюз до остальных рыночных данных
#   to_response - собрать CheckResponse из снимков и расчётов
#   DEFAULT_TOTAL_TIMEOUT_SECONDS - общий таймаут сбора снимков
#   DEFAULT_PREPARE_TIMEOUT_SECONDS - предел подготовки: профиль счёта
#   KIND_TO_CLASS - соответствие типа инструмента MCP классу квалификации
# END_MODULE_MAP
"""Оркестрация /check.

Профиль пользователя запрашивается первым: клиент без квалификации получает отказ до того,
как сервис начнёт тянуть стакан и свечи. Снимки собираются параллельно под общим таймаутом;
частичная деградация превращается в warnings и отсутствие альтернативы, а не в 500.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import structlog
import time
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Awaitable, Callable, ClassVar, Mapping, Sequence

from app.account.snapshot import (
    AccountError,
    AccountSnapshot,
    build_account_snapshot,
    days_before,
    days_until,
    nearest_dividend,
    parse_profile,
)
from app.api.schemas import (
    ThresholdsView,
    Alternative as AlternativeModel,
    AnomalyRecord,
    DividendFacts,
    DividendRecord,
    AsIsExecution,
    BookView,
    CheckRequest,
    CheckResponse,
    Execution,
    Flag as FlagModel,
    InstrumentInfo,
    IsExecution,
    OrderEcho,
    SourceRecord,
    format_bps,
    format_money,
)
from app.checks.anomalies import detect_anomalies
from app.checks.flags import (
    build_flags,
    concentration_flag,
    costs_flag,
    eligibility_flag,
    margin_flag,
    slippage_flag,
)
from app.checks.thresholds import Thresholds
from app.execution.alternatives import WARNING_UPPER_BOUND, Alternative, build_alternative
from app.execution.book import ExecutionError, walk_the_book
from app.llm.investigation import (
    INVESTIGATION_TIMEOUT_SECONDS,
    InvestigationResult,
    run_investigation,
)
from app.llm.orchestrator import NarrativeResult, ToolResult, run_narrative
from app.execution.is_cost import decompose_is, order_notional
from app.execution.price import validate_limit_price
from app.market.snapshot import (
    MarketError,
    MarketSnapshot,
    UnsupportedInstrumentClass,
    build_snapshot,
    is_instrument_uid,
    load_instrument_static,
)
from app.mcp.client import MCPClient, MCPError, call_with_source, MCPTimeout, MCPUnavailable
from app.service.errors import (
    InstrumentMissing,
    McpTimedOut,
    QualificationRestricted,
    to_api_error,
)

DEFAULT_TOTAL_TIMEOUT_SECONDS = 8.0
# Профиль счёта нужен только для квалификации: свой предел, чтобы не съесть общий бюджет.
DEFAULT_PREPARE_TIMEOUT_SECONDS = 3.0
KIND_TO_CLASS = {
    "INSTRUMENT_TYPE_SHARE": "share",
    "INSTRUMENT_TYPE_BOND": "bond",
    "INSTRUMENT_TYPE_ETF": "share",
}


# START_CONTRACT: require_qualification
#   PURPOSE: Отказать клиенту без квалификации до запроса стакана, свечей и счёта.
#   INPUTS: { profile: Profile - профиль пользователя, instrument_kind: str - тип инструмента }
#   OUTPUTS: { None - проверка пройдена }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: require_qualification
def require_qualification(profile: Any, instrument_kind: str) -> None:
    instrument_class = KIND_TO_CLASS.get(instrument_kind, "share")
    if not profile.may_trade(instrument_class):
        raise QualificationRestricted()


# START_CONTRACT: check_fingerprint
#   PURPOSE: Отпечаток заявки для сверки кэша проверок: один и тот же запрос — одна проверка.
#   INPUTS: { request: CheckRequest - заявка }
#   OUTPUTS: { str - хеш канонического представления заявки }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: check_fingerprint
def check_fingerprint(request: CheckRequest) -> str:
    payload = request.model_dump(by_alias=True, mode="json", exclude_none=True)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class CheckService:
    client: MCPClient
    thresholds: Thresholds | None = None
    total_timeout_seconds: float = DEFAULT_TOTAL_TIMEOUT_SECONDS
    prepare_timeout_seconds: float = DEFAULT_PREPARE_TIMEOUT_SECONDS
    clock: Callable[[], float] = time.perf_counter
    id_factory: Callable[[], uuid.UUID] = uuid.uuid4
    today: date | None = None
    # Последние проверки по requestId: текст карточки и расследование приходят отдельными
    # запросами и не должны заново гонять полный расчёт (при троттлинге он не укладывается
    # в бюджет: живой замер 30.11 дал три таймаута подряд).
    RECENT_LIMIT: ClassVar[int] = 16
    _recent: dict[str, tuple[CheckResponse, str]] = field(default_factory=dict, init=False, repr=False)

    # START_CONTRACT: CheckService.check
    #   PURPOSE: Собрать ответ /check, соблюдая порядок квалификации и общий таймаут снимков.
    #   INPUTS: { request: CheckRequest - заявка }
    #   OUTPUTS: { CheckResponse - ответ контракта }
    #   SIDE_EFFECTS: [сетевые вызовы MCP]
    # END_CONTRACT: CheckService.check
    async def check(self, request: CheckRequest) -> CheckResponse:
        """Проверка с общим бюджетом: подготовка и снимки вместе, а не по отдельности."""
        try:
            async with asyncio.timeout(self.total_timeout_seconds):
                response = await self._check_within_budget(request)
                self._remember(response, request)
                return response
        except TimeoutError as error:
            raise McpTimedOut(
                f"Источник не ответил за {self.total_timeout_seconds:.1f} с"
            ) from error

    async def _check_within_budget(self, request: CheckRequest) -> CheckResponse:
        started = self.clock()
        thresholds = self.thresholds or Thresholds.from_env()
        sources: list[Mapping[str, Any]] = []
        warnings: list[str] = []

        try:
            try:
                profile_raw = await asyncio.wait_for(
                    call_with_source(self.client, "invest_get_user_info", {}, sources),
                    self.prepare_timeout_seconds,
                )
            except (TimeoutError, asyncio.TimeoutError):
                # Квалификационный гейт закрыт по умолчанию: показывать расчёт по квалификационному
                # инструменту, не зная статуса клиента, нельзя (ЦБ ИН-02-59/92, ADR-0026).
                raise McpTimedOut(
                    f"Профиль счёта не получен за {self.prepare_timeout_seconds:.1f} с: "
                    "квалификация не проверена"
                ) from None
            profile = parse_profile(profile_raw)
            instrument = await self._load_instrument(request, sources)
            require_qualification(profile, instrument.instrument_kind)

            instrument_key = {
                "ticker": instrument.ticker or request.instrument.ticker or "",
                "class_code": instrument.class_code or request.instrument.class_code or "",
                "instrument_uid": instrument.instrument_uid or request.instrument.instrument_uid or "",
            }

            market, account = await asyncio.wait_for(
                asyncio.gather(
                    build_snapshot(
                        self.client,
                        ticker=instrument_key["ticker"] or None,
                        class_code=instrument_key["class_code"] or None,
                        instrument_uid=instrument_key["instrument_uid"] or None,
                        depth=request.depth,
                        # Статика уже загружена для квалификации: второй запрос к брокеру и вторая
                        # запись в sources были лишними.
                        instrument=instrument,
                    ),
                    build_account_snapshot(
                        self.client,
                        account_id=request.account_id,
                        ticker=instrument_key["ticker"],
                        class_code=instrument_key["class_code"],
                        instrument_uid=instrument_key["instrument_uid"],
                        direction=request.direction,
                        quantity=request.quantity,
                        price=Decimal(request.price or "0"),
                        risk_level_code="",
                        asset_uid=instrument.asset_uid,
                        sector_lookup_limit=thresholds.sector_lookup_limit,
                    ),
                ),
                timeout=max(0.05, self.total_timeout_seconds - (self.clock() - started)),
            )
        except QualificationRestricted:
            raise
        except (
            MCPTimeout,
            MCPUnavailable,
            UnsupportedInstrumentClass,
            AccountError,
            MarketError,
            ExecutionError,
            MCPError,
            asyncio.TimeoutError,
        ) as error:
            # Одно место переводит домен и MCP в коды контракта: тексты берутся из M-SERVICE-ERRORS.
            raise to_api_error(error) from error

        if request.order_type == "limit" and request.price is not None:
            validate_limit_price(
                request.price,
                tick_size=market.instrument.tick_size,
                limit_up=market.book.limit_up,
                limit_down=market.book.limit_down,
            )

        sources.extend(market.sources)
        sources.extend(account.sources)
        warnings.extend(market.warnings)
        warnings.extend(account.warnings)

        try:
            return to_response(
                request=request,
                market=market,
                account=account,
                thresholds=thresholds,
                sources=sources,
                warnings=warnings,
                request_id=self.id_factory(),
                latency_ms=int((self.clock() - started) * 1000),
                today=self.today or date.today(),
            )
        except (ExecutionError, AccountError, MarketError) as error:
            # Тот же маппер, но рыночные данные здесь приходят из расчёта, а не из снимка.
            raise to_api_error(error, label="Данные рынка недоступны") from error

    async def _load_instrument(
        self, request: CheckRequest, sources: list[Mapping[str, Any]]
    ) -> Any:
        uid = request.instrument.instrument_uid
        if is_instrument_uid(uid):
            identity: dict[str, Any] = {"instrumentId": uid, "idType": "INSTRUMENT_ID_TYPE_UID"}
        else:
            ticker = request.instrument.ticker or ""
            class_code = request.instrument.class_code or ""
            # Брокер ждёт тикер и класс отдельными полями: склейка "TICKER_CLASS" проходит
            # только для акций, а облигация и фонд по ней не находятся (замер 30.11.2026).
            identity = {
                "instrumentId": ticker,
                "classCode": class_code,
                "idType": "INSTRUMENT_ID_TYPE_TICKER",
            }
        instrument = await load_instrument_static(
            self.client, identity, request.instrument.class_code, sources
        )
        if instrument is None:
            raise InstrumentMissing("Инструмент не найден по переданной идентификации")
        return instrument

    # START_CONTRACT: CheckService.narrative
    #   PURPOSE: Собрать текст карточки поверх уже посчитанных чисел: инструменты модели исполняются
    #     тем же клиентом MCP, что и расчёт, а числа берутся из ответа проверки.
    #   INPUTS: { request: CheckRequest - заявка, llm: клиент модели с complete() }
    #   OUTPUTS: { NarrativeResult - текст, деградация, источники и метрики времени }
    #   SIDE_EFFECTS: [сетевые вызовы MCP и модели]
    # END_CONTRACT: CheckService.narrative
    async def narrative(
        self,
        request: CheckRequest,
        llm: Any,
        on_delta: Callable[[str], Awaitable[None]] | None = None,
        response: CheckResponse | None = None,
    ) -> NarrativeResult:
        response = response or await self.check(request)
        payload = response.model_dump(by_alias=True, mode="json")

        async def call_tool(name: str, arguments: dict[str, Any]) -> ToolResult:
            result = await self.client.call_tool(name, dict(arguments))
            return ToolResult(data=result.data, cached=result.cached)

        return await run_narrative(
            llm, call_tool, payload, account_id=str(request.account_id), on_delta=on_delta
        )

    # START_CONTRACT: CheckService.investigate
    #   PURPOSE: Расследовать аномалию заявки: аномалии берутся из проверки, доказательства — из
    #     инструментов MCP тем же клиентом, объяснение пишет модель, числа сверяет код.
    #   INPUTS: { request: CheckRequest - заявка, llm: клиент модели с complete() }
    #   OUTPUTS: { tuple[CheckResponse, InvestigationResult] - проверка и результат расследования }
    #   SIDE_EFFECTS: [сетевые вызовы MCP и модели]
    # END_CONTRACT: CheckService.investigate
    # Последние проверки по requestId: текст карточки и расследование приходят отдельными
    # запросами, и повторный полный расчёт при троттлинге брокера не укладывается в бюджет
    # (живой замер 30.11: три таймаута подряд). Храним немного и по факту запроса.

    def _remember(self, response: CheckResponse, request: CheckRequest) -> None:
        key = (response.request_id or "").strip()
        if not key:
            return
        self._recent[key] = (response, check_fingerprint(request))
        while len(self._recent) > self.RECENT_LIMIT:
            self._recent.pop(next(iter(self._recent)))

    def recall(self, check_id: str | None, request: CheckRequest) -> CheckResponse | None:
        """Найти проверку по идентификатору и сверить её с телом запроса.

        Заголовок `X-Check-Id` присылает клиент, поэтому доверять ему нельзя: без сверки
        клиент с устаревшим идентификатором получил бы аномалии, числа и `requestId` другой
        заявки (и другого счёта) — нашло ретро-ревью 30.11.2026. Сверяем отпечаток заявки.
        """
        key = (check_id or "").strip()
        if not key:
            return None
        stored = self._recent.get(key)
        if stored is None:
            return None
        response, fingerprint = stored
        if fingerprint != check_fingerprint(request):
            # Логгер создаём на месте: модульный, созданный в середине импортов, обходит
            # настройку логирования в тестах (тесты логов ломались из-за порядка импортов).
            structlog.get_logger("check_service").warning(
                "check_cache_fingerprint_mismatch", checkId=key
            )
            return None
        return response

    async def investigate(
        self,
        request: CheckRequest,
        llm: Any,
        response: CheckResponse | None = None,
        on_delta: Callable[[str], Awaitable[None]] | None = None,
    ) -> tuple[CheckResponse, InvestigationResult]:
        response = response or await self.check(request)
        anomalies = [anomaly.model_dump() for anomaly in response.anomalies]
        if not anomalies:
            # Спокойная заявка: ни модели, ни инструментов — расследовать нечего.
            return response, InvestigationResult(text="", degraded=False)
        if llm is None:
            return response, InvestigationResult(text="", degraded=True, reason="disabled")

        payload = response.model_dump(by_alias=True, mode="json")

        async def call_tool(name: str, arguments: dict[str, Any]) -> ToolResult:
            result = await self.client.call_tool(name, dict(arguments))
            return ToolResult(data=result.data, cached=result.cached)

        try:
            result = await asyncio.wait_for(
                run_investigation(
                    llm,
                    call_tool,
                    payload,
                    anomalies,
                    account_id=str(request.account_id),
                    on_delta=on_delta,
                ),
                timeout=INVESTIGATION_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            # Бюджет исчерпан по времени: показываем незавершённость, а не выдумку.
            result = InvestigationResult(text="", degraded=True, reason="timeout")
        return response, result


# START_CONTRACT: to_response
#   PURPOSE: Собрать CheckResponse: расчёты, пять флагов, источники и предупреждения.
#   INPUTS: { request, market, account, thresholds, sources, warnings, request_id, latency_ms, today }
#   OUTPUTS: { CheckResponse - ответ контракта }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: to_response
def to_response(
    *,
    request: CheckRequest,
    market: MarketSnapshot,
    account: AccountSnapshot,
    thresholds: Thresholds,
    sources: Sequence[Mapping[str, Any]],
    warnings: Sequence[str],
    request_id: uuid.UUID,
    latency_ms: int,
    today: date,
) -> CheckResponse:
    quantity = Decimal(request.quantity)
    side = request.direction
    book = market.book
    # Дивидендные факты: ближайший будущий дивиденд, если данные вообще получены.
    nearest = nearest_dividend(account.dividends, today) if account.dividends_checked else None
    dividend_facts = DividendFacts(
        checked=account.dividends_checked,
        nearest=(
            DividendRecord(
                lastBuyDate=nearest.last_buy_date.isoformat() if nearest.last_buy_date else None,
                recordDate=nearest.record_date.isoformat() if nearest.record_date else None,
                paymentDate=nearest.payment_date.isoformat() if nearest.payment_date else None,
                declaredDate=nearest.declared_date.isoformat() if nearest.declared_date else None,
                amountPerShare=format_money(nearest.net) if nearest.net is not None else None,
                currency=nearest.currency,
                yieldPercent=(
                    f"{nearest.dividend_yield:.2f}" if nearest.dividend_yield is not None else None
                ),
                regularity=nearest.regularity,
                daysToLastBuy=days_before(nearest.last_buy_date, today),
                daysToRecord=days_before(nearest.record_date, today),
                daysToPayment=days_before(nearest.payment_date, today),
                estimated=nearest.net is None or nearest.dividend_yield is None,
            )
            if nearest is not None
            else None
        ),
    )
    tick = market.instrument.tick_size

    sigma_d = market.daily.sigma_d if market.daily is not None else None
    volume_d = market.daily.volume_d if market.daily is not None else None
    limit_price = Decimal(request.price) if request.order_type == "limit" and request.price else None
    walk = walk_the_book(
        book,
        side,
        quantity,
        sigma_d,
        volume_d,
        allow_unknown_extrapolation=market.daily is None,
        limit_price=limit_price,
    )
    first_price = book.best_ask if side == "buy" else book.best_bid
    breakdown = decompose_is(
        mid=book.mid,
        first_price=first_price,
        walk=walk,
        quantity=quantity,
        lot_size=Decimal(market.instrument.lot_size),
        fee=account.order_price.commission,
        side=side,
    )
    alternative = build_alternative(
        book,
        market.candles_1m,
        side=side,
        tick=tick,
        horizon_minutes=request.horizon_minutes,
        as_is_total_bps=breakdown.total_bps,
        fees_bps=breakdown.fees_bps,
        as_is_filled_lots=walk.filled_lots,
    )

    all_warnings = list(warnings)
    if limit_price is not None and walk.filled_lots <= 0:
        all_warnings.append(
            f"Немедленного исполнения нет: лимит {format_money(limit_price)} ₽ не пересекает стакан. "
            "Заявка останется в очереди."
        )
    elif limit_price is not None and walk.filled_lots < quantity:
        all_warnings.append(
            f"Лимит исполняется частично: {int(walk.filled_lots)} из {request.quantity} лотов. "
            "Остаток останется в заявке."
        )
    if (
        limit_price is None
        and walk.filled_lots < quantity
        and walk.estimated
        and walk.impact_extra_bps == Decimal(0)
    ):
        all_warnings.append(
            "Остаток за видимым объёмом не оценён: в свечах нет движения или объёма. "
            "Показан удар только по видимой части стакана."
        )
    if alternative is None:
        all_warnings.append("Альтернатива не построена: нет свечей или торги закрыты.")
    else:
        all_warnings.append(WARNING_UPPER_BOUND)
    share_before, share_after, sector_after, base_rub, base_source = _concentration(
        quantity, market, account, side
    )
    # Отдельного предупреждения здесь нет: о неполных секторах уже сказал снимок счёта
    # («Секторы части позиций не получены»), а два текста про одно и то же сбивают с толку.
    margin = _margin(quantity, market, account, side)
    event_days = days_until(
        [event.payment_date for event in account.dividends] + [event.at for event in account.bond_events],
        today,
        thresholds.event_horizon_days,
    )
    # Аномалии считаются по тем же данным, что и флаги: отдельного источника не появляется.
    anomalies = detect_anomalies(
        book=book,
        candles=market.candles_1m,
        event_days=event_days,
        share_before=share_before,
        share_after=share_after,
        sector_after=sector_after,
        thresholds=thresholds,
        horizon_minutes=request.horizon_minutes,
        dividend=nearest_dividend(account.dividends, today) if account.dividends_checked else None,
        today=today,
    )

    flags = build_flags(
        [
            slippage_flag(walk.slippage_bps, sources, thresholds),
            concentration_flag(
                share_after,
                sector_after,
                sources,
                thresholds,
                # «Оценка» — когда в расчёте есть оценочная часть: не собраны секторы позиций
                # ИЛИ не получен сектор самой бумаги (тогда доля сектора не посчитана вовсе).
                # Норматив C-001-R2: «при отсутствии сектора флаг помечается estimated=true».
                estimated=not account.sectors_complete or sector_after is None,
                base_rub=base_rub if base_rub > 0 else None,
                base_source=base_source,
            ),
            margin_flag(
                margin.coverage,
                margin.required_margin,
                sources,
                thresholds,
                estimated=account.risk_rate_estimated,
                reason=margin.reason,
                level_after=margin.level_after,
                distance_to_call_rub=margin.distance_to_call_rub,
                distance_to_call_share=margin.distance_to_call_share,
                missing_funds=margin.missing_funds,
                threshold_set=margin.threshold_set,
            ),
            costs_flag(breakdown.fees_bps, walk.slippage_bps, event_days, sources, thresholds),
            eligibility_flag(
                status=market.trading.status,
                order_type=request.order_type,
                limit_orders=market.trading.limit_orders,
                market_orders=market.trading.market_orders,
                bestprice_orders=market.trading.bestprice_orders,
                api_trade_available=market.instrument.api_trade_available,
                sources=sources,
            ),
        ]
    )

    return CheckResponse(
        contractVersion=1,
        requestId=str(request_id),
        latencyMs=latency_ms,
        snapshotAt=book.orderbook_ts.isoformat(),
        instrument=InstrumentInfo(
            ticker=market.instrument.ticker,
            classCode=market.instrument.class_code,
            instrumentUid=market.instrument.instrument_uid,
            lotSize=market.instrument.lot_size,
            tickSize=format_money(market.instrument.tick_size),
            priceCurrency=market.instrument.price_currency,
        ),
        order=OrderEcho(
            direction=side,
            quantity=request.quantity,
            orderType=request.order_type,
            price=request.price,
        ),
        book=BookView(
            bestBid=format_money(book.best_bid),
            bestAsk=format_money(book.best_ask),
            mid=format_money(book.mid),
            spreadBps=format_bps(book.spread_bps),
            bidLevels=book.bid_levels,
            askLevels=book.ask_levels,
            limitUp=format_money(book.limit_up) if book.limit_up is not None else None,
            limitDown=format_money(book.limit_down) if book.limit_down is not None else None,
            estimated=False,
        ),
        execution=Execution(
            # Сумма заявки — номинал по её цене, а не «номинал плюс IS»: задержка и влияние уже
            # сидят в средней цене исполнения, а стоимость неисполненной части — не списание.
            # Для лимита цена фиксирована, для рыночной суммы нет — берём среднюю цену и помечаем
            # оценкой. Так же считает производную для текста модели (derived.orderValueRub).
            orderValueRub=format_money(_order_value_rub(walk, request, market.instrument.lot_size)),
            orderValueEstimated=request.price is None,
            asIs=AsIsExecution(
                vwap=format_money(walk.vwap),
                slippageBps=format_bps(walk.slippage_bps),
                worstPrice=format_money(walk.worst_price),
                filledLots=int(walk.filled_lots),
                coverage=float(round(walk.coverage, 4)),
                impactExtraBps=format_bps(walk.impact_extra_bps),
                impactExtraRangeBps=[format_bps(value) for value in walk.impact_extra_range_bps]
                if walk.impact_extra_range_bps
                else None,
                estimated=walk.estimated,
                status=_fill_status(
                    request.order_type,
                    max(int(request.quantity) - int(walk.filled_lots), 0),
                ),
                remainingLots=max(int(request.quantity) - int(walk.filled_lots), 0),
            ),
            is_=IsExecution(
                totalBps=format_bps(breakdown.total_bps),
                delayBps=format_bps(breakdown.delay_bps),
                impactBps=format_bps(breakdown.impact_bps),
                opportunityBps=format_bps(breakdown.opportunity_bps),
                feesBps=format_bps(breakdown.fees_bps),
                timingBps=format_bps(breakdown.timing_bps),
                totalRub=format_money(breakdown.total_rub),
            ),
        ),
        alternative=_alternative_model(alternative),
        thresholds=ThresholdsView(
            shareWarning=float(thresholds.share_warning),
            shareInfo=float(thresholds.share_info),
            sectorWarning=float(thresholds.sector_warning),
            sectorInfo=float(thresholds.sector_info),
            marginWarning=float(thresholds.margin_warning),
            marginInfo=float(thresholds.margin_info),
            slippageInfo=float(thresholds.slippage_info),
            slippageWarning=float(thresholds.slippage_warning),
            costsInfo=float(thresholds.costs_info),
            costsWarning=float(thresholds.costs_warning),
            eventHorizonDays=int(thresholds.event_horizon_days),
        ),
        flags=[
            FlagModel(
                id=flag.id,
                severity=flag.severity,
                values=flag.values,
                message=flag.message,
                sources=[SourceRecord(**dict(entry)) for entry in flag.sources],
                estimated=flag.estimated,
            )
            for flag in flags
        ],
        sources=[SourceRecord(**dict(entry)) for entry in sources],
        warnings=all_warnings,
        dividends=dividend_facts,
        anomalies=[AnomalyRecord(**anomaly.to_payload()) for anomaly in anomalies],
    )


# START_CONTRACT: _concentration
#   PURPOSE: Доля бумаги и сектора до и после сделки с учётом направления.
#   INPUTS: { quantity: Decimal - лоты, market: MarketSnapshot, account: AccountSnapshot, side: str }
#   OUTPUTS: { tuple - доля до, доля после, доля сектора после или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _concentration
def _concentration(
    quantity: Decimal, market: MarketSnapshot, account: AccountSnapshot, side: str
) -> tuple[Decimal | None, Decimal | None, Decimal | None, Decimal, str]:
    # База — стоимость портфеля по брокеру (`totalAmountPortfolio`), а не сумма позиций: иначе
    # доля маленькой заявки на счёте с деньгами выглядела огромной, а заявка больше портфеля
    # давала пятизначные проценты (C-039).
    base, base_source = account.portfolio.portfolio_base()
    if base <= 0:
        base, base_source = account.margin.liquid_portfolio, "liquid"
    if base <= 0:
        return None, None, None, ZERO, "none"
    position = account.portfolio.position_for(market.instrument.instrument_uid)
    if position is None:
        fallback = f"{market.instrument.ticker}_{market.instrument.class_code}"
        position = account.portfolio.position_for(fallback)
    existing = position.value if position is not None else Decimal(0)
    trade_value = order_notional(quantity, market.instrument.lot_size, market.book.mid)
    # Направление важно: покупка увеличивает позицию, продажа уменьшает; ниже нуля не уходим.
    delta = _signed_trade_value(trade_value, side)
    share_before = max(existing, Decimal(0)) / base * Decimal(100)
    # Сделка меняет состав портфеля, но не его стоимость: покупка превращает деньги в бумагу,
    # продажа — наоборот. Поэтому знаменатель один, а доля может быть больше 100%: это честный
    # сигнал «заявка/позиция больше портфеля», и показывать надо это словами, а не менять базу.
    share_after = max(existing + delta, Decimal(0)) / base * Decimal(100)
    sector_after = _sector_share(market, account, trade_value, base, side)
    return share_before, share_after, sector_after, base, base_source


# START_CONTRACT: _signed_trade_value
#   PURPOSE: Знак сделки для доли: покупка увеличивает позицию, продажа уменьшает.
#   INPUTS: { trade_value: Decimal - стоимость заявки, side: str - buy или sell }
#   OUTPUTS: { Decimal - приращение позиции со знаком }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _signed_trade_value
def _signed_trade_value(trade_value: Decimal, side: str) -> Decimal:
    """Продажа уменьшает позицию: без знака сокращение выглядело бы ростом риска."""
    return trade_value if side == "buy" else -trade_value


# START_CONTRACT: _sector_share
#   PURPOSE: Посчитать долю сектора после сделки: позиции того же сектора плюс заявка.
#   INPUTS: { market: MarketSnapshot - снимок рынка, account: AccountSnapshot - снимок счёта,
#             trade_value: Decimal - стоимость заявки, liquid: Decimal - ликвидная часть портфеля }
#   OUTPUTS: { Decimal | None - доля сектора в процентах или None, если данных не хватает }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _sector_share
def _sector_share(
    market: MarketSnapshot,
    account: AccountSnapshot,
    trade_value: Decimal,
    base: Decimal,
    side: str,
) -> Decimal | None:
    """Доля сектора: бумажные позиции того же сектора плюс заявка с учётом направления."""
    if not account.sector or not account.sectors_complete:
        return None
    # Суммы по секторам считает снимок счёта; здесь только арифметика доли.
    same_sector = account.sector_totals.get(account.sector, Decimal(0))
    delta = _signed_trade_value(trade_value, side)
    return max(same_sector + delta, Decimal(0)) / base * Decimal(100)


# START_CONTRACT: _distance_share
#   PURPOSE: Выразить расстояние до требования долей ликвидной части, если обе величины известны.
#   INPUTS: { metrics: MarginMetrics - метрики маржи счёта }
#   OUTPUTS: { Decimal | None - доля расстояния или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _distance_share
def _distance_share(metrics: "MarginMetrics") -> Decimal | None:
    distance = metrics.distance_to_call()
    if distance is None or metrics.liquid_portfolio <= 0:
        return None
    return distance / metrics.liquid_portfolio


# START_CONTRACT: _order_value_rub
#   PURPOSE: Сумма, которая спишется по заявке: исполненная часть по средней цене плюс издержки сделки.
#   INPUTS: { walk: WalkResult - проход по стакану, breakdown: IsBreakdown - разложение издержек,
#             lot_size: Decimal - размер лота }
#   OUTPUTS: { Decimal - сумма в рублях }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _order_value_rub
def _order_value_rub(walk: WalkResult, request: CheckRequest, lot_size: Decimal) -> Decimal:
    """Номинал заявки: количество × лот × цена. Для лимита цена фиксирована, для рынка — средняя.

    Цена берётся в той же записи, в какой её видит клиент (четыре знака — `format_money`): иначе
    сумма заявки не сходится с ценой в ответе на длинных заявках, и живой эталон это ловит.
    """
    price = Decimal(str(request.price)) if request.price is not None else walk.vwap
    shown_price = price.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return order_notional(Decimal(int(request.quantity)), lot_size, shown_price)


# START_CONTRACT: _fill_status
#   PURPOSE: Машинная судьба заявки: исполнена полностью, частично или остаток в очереди.
#   INPUTS: { order_type: str - тип заявки, remaining_lots: int - неисполненный остаток в лотах }
#   OUTPUTS: { str - full | partial | queued }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _fill_status
def _fill_status(order_type: str, remaining_lots: int) -> str:
    """Судьба заявки: полное исполнение, остаток в очереди или частичное исполнение.

    Значения «не исполнена» нет: рыночная заявка, не нашедшая объёма, завершается ошибкой
    расчёта ещё в проходе по стакану (`ExecutionError`), а лимит с остатком встаёт в очередь.
    Мёртвое значение снято из контракта вместе с моделью и типами (T-001 бандла C-034).
    """
    if remaining_lots <= 0:
        return "full"
    if order_type == "limit":
        return "queued"
    return "partial"


# START_CONTRACT: MarginAssessment
#   PURPOSE: Свести маржинальные величины заявки: ГО, оценку покрытия, уровень брокера и расстояние до требования.
#   INPUTS: { required_margin, coverage, reason, level_after, distance_to_call_rub,
#             distance_to_call_share, missing_funds, threshold_set }
#   OUTPUTS: { MarginAssessment - картина маржи по заявке }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: MarginAssessment
@dataclass(frozen=True)
class MarginAssessment:
    required_margin: Decimal | None = None
    coverage: Decimal | None = None
    reason: str | None = None
    level_after: Decimal | None = None
    distance_to_call_rub: Decimal | None = None
    distance_to_call_share: Decimal | None = None
    missing_funds: Decimal | None = None
    threshold_set: bool = False


# START_CONTRACT: _margin
#   PURPOSE: Посчитать ГО заявки, нашу оценку покрытия и уровень в шкале брокера с расстоянием до требования.
#   INPUTS: { quantity: Decimal, market: MarketSnapshot, account: AccountSnapshot, side: str }
#   OUTPUTS: { MarginAssessment - картина маржи по заявке }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _margin
def _margin(
    quantity: Decimal, market: MarketSnapshot, account: AccountSnapshot, side: str
) -> MarginAssessment:
    """Две величины не подменяют друг друга (C-031).

    Покрытие — наша оценка, к ней относятся пороги внимания и предупреждения. Уровень — шкала
    брокера `(портфель − мин. маржа) / (нач. маржа − мин. маржа)`. Расстояние до требования
    считается только когда брокер задал минимальную маржу: в песочнице она нулевая, и тогда
    честнее сообщить, что порога нет, чем показать отношение к нулю.
    """
    rate = account.risk_rate
    metrics = account.margin
    if rate is None:
        # Ставки нет — ГО и уровень не считаются, но состояние порога и расстояние до требования
        # известны из снимка счёта: объявлять порог незаданным из-за отсутствия ставки нельзя
        # (нашло ревью C-031).
        return MarginAssessment(
            required_margin=None,
            coverage=None,
            reason="no_rate",
            distance_to_call_rub=metrics.distance_to_call(),
            distance_to_call_share=_distance_share(metrics),
            missing_funds=metrics.amount_of_missing_funds,
            threshold_set=metrics.call_threshold_set,
        )

    notional = order_notional(quantity, market.instrument.lot_size, market.book.mid)
    margin_rub = notional * (rate.long_rate if side == "buy" else rate.short_rate)
    coverage = metrics.sufficiency_after(margin_rub)
    reason = None
    if metrics.starting_margin <= Decimal(0):
        # Счёт без начальной маржи (песочница): отношение покрытия обессмыслено — на маленькое
        # ГО оно даёт тысячи раз, и такое число нельзя показывать клиенту (C-031).
        coverage, reason = None, "no_margin"
    elif coverage is None:
        reason = "no_leverage"
    distance = metrics.distance_to_call()
    return MarginAssessment(
        required_margin=margin_rub,
        coverage=coverage,
        reason=reason,
        level_after=metrics.level_after(margin_rub),
        distance_to_call_rub=distance,
        distance_to_call_share=_distance_share(metrics),
        missing_funds=metrics.amount_of_missing_funds,
        threshold_set=metrics.call_threshold_set,
    )


def _alternative_model(alternative: Alternative | None) -> AlternativeModel | None:
    if alternative is None:
        return None
    return AlternativeModel(
        price=format_money(alternative.price),
        expectedFillProbability=float(round(alternative.expected_fill_probability, 4)),
        expectedCostBps=format_bps(alternative.expected_cost_bps),
        deltaVsAsIsBps=(
            format_bps(alternative.delta_vs_as_is_bps)
            if alternative.delta_vs_as_is_bps is not None
            else None
        ),
        horizonMinutes=alternative.horizon_minutes,
        gridSize=alternative.grid_size,
        estimated=alternative.estimated,
        queueAheadLots=float(alternative.queue_ahead_lots),
        volumeToPriceLots=float(alternative.volume_to_price_lots),
        depthTruncated=alternative.depth_truncated,
    )
