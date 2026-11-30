# START_MODULE_CONTRACT
#   PURPOSE: HTTP-слой: POST /check и POST /orders, каталог инструментов, маппинг ошибок, проверка ответов схемой.
#   SCOPE: Роуты, обработчики исключений, проверка схем перед отправкой. Расчёты — M-CHECK-SERVICE,
#           отправка — M-ORDER-SEND, каталог — M-INSTRUMENT-CATALOG.
#   DEPENDS: M-CHECK-SERVICE, M-ORDER-SEND, M-CHECK-API, M-INSTRUMENT-CATALOG
#   LINKS: M-CHECK-API, M-ORDER-SEND, M-INSTRUMENT-CATALOG, V-M-CHECK-API, V-M-ORDER-SEND
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   router - маршруты API
#   check - POST /check
#   narrative - POST /check/narrative: текст карточки поверх посчитанных чисел
#   narrative_stream - текст карточки потоком (SSE): дельты, готовый ответ, ошибка
#   investigate_stream - объяснение аномалий потоком (SSE)
#   investigate - POST /check/investigate: расследование аномалии заявки
#   cached_state - значение из app.state, созданное не более одного раза
#   check_service - сервис проверки заявки на процесс
#   order_sender - отправитель заявок на процесс
#   llm_client - ленивый клиент модели из окружения и .env
#   create_order - POST /orders
#   list_accounts - GET /accounts
#   journal_store - хранилище журнала на процесс из настроек
#   journal_export_enabled - выключена ли выгрузка журнала (по умолчанию выключена)
#   journal_session - идентификатор сессии из заголовка
#   record - записать событие журнала, не ломая ответ клиенту
#   JOURNAL_SCHEMA - файл схемы контракта журнала
#   validate_response - проверить ответ ручки схемой контракта
#   journal_event - POST /journal/events: событие от клиента
#   journal_export - GET /journal/export.csv: журнал таблицей
#   journal_report - GET /journal/summary: сводка и целостность цепочки
#   INSTRUMENTS_SCHEMA - файл схемы контракта каталога инструментов
#   INSTRUMENT_KINDS - классы каталога, которые принимает ручка
#   DEFAULT_INSTRUMENTS_LIMIT - предел выдачи списка по умолчанию
#   MAX_INSTRUMENTS_LIMIT - максимальный предел выдачи списка
#   MAX_INSTRUMENTS_QUERY_LENGTH - предел длины строки поиска: длиннее — 422 INVALID_REQUEST
#   instrument_summary_payload - строка каталога в JSON контракта
#   instrument_card_payload - карточка инструмента в JSON контракта
#   instruments_budget - бюджет сервиса инструментов на процесс из настроек
#   instrument_catalog - каталог инструментов на процесс поверх клиента MCP
#   instruments_error - доменная ошибка каталога в код контракта
#   list_instruments - GET /v1/instruments: поиск по запросу или избранное клиента
#   instrument_card - GET /v1/instruments/{uid}: карточка инструмента
#   log - логгер HTTP-слоя
#   api_error_handler - ApiError в конверт ошибки с кодом и статусом
#   validation_error_handler - ValidationError в INVALID_REQUEST 422
#   unexpected_error_handler - непредвиденная ошибка в конверт INTERNAL 500
# END_MODULE_MAP
"""HTTP-слой /check.

Ответ проверяется схемой контракта до отправки: расхождение модели и схемы — это 500 INTERNAL,
а не тихая отправка неверного тела. Ошибки MCP, инструмента и квалификации маппятся в коды спеки.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any, Callable, Literal, Mapping

from fastapi import APIRouter, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
import os
import uuid

import structlog

from app.api.contract_schema import ContractViolation, load_schema, validate_or_raise
from app.instruments.service import (
    InstrumentCard,
    InstrumentCatalog,
    InstrumentNotFound,
    InstrumentNotTradable,
    InstrumentSummary,
)
from app.journal.report import summary as journal_summary, to_csv, verify_file
from app.journal.store import JournalStore, safe_session
from app.api.schemas import (
    CheckRequest,
    JournalEventRequest,
    JournalEventResponse,
    CheckResponse,
    InvestigationFact,
    InvestigationResponse,
    NarrativeResponse,
    NarrativeSource,
)
from app.mcp.budget import InstrumentsBudget, InstrumentsBudgetExhausted
from app.orders.send import ORDER_SCHEMA, OrderRequest, OrderResponse, OrderSender
from app.service.check_service import CheckService
from app.llm.client import create_llm_client, parse_timeout
from app.config import REPO_ROOT, journal_settings_from_env, load_env_file
from app.mcp.client import MCPError, MCPTimeout, MCPUnavailable
from app.service.errors import (
    ApiError,
    InstrumentMissing,
    InstrumentNotTradableError,
    InstrumentsBudgetExhaustedError,
    InternalFailure,
    to_api_error,
)

router = APIRouter()
# Логгер HTTP-слоя: используется в record(), чтобы сбой журнала был виден, но не ломал ответ.
log = structlog.get_logger("http")

# Отсутствие значения в app.state отличается от явно записанного None: клиент модели может быть
# «не настроен», и это уже готовый ответ, а не повод создавать его заново на каждом запросе.
_MISSING = object()


# START_CONTRACT: cached_state
#   PURPOSE: Взять значение из app.state или создать его один раз: сервис проверки, клиент модели,
#     отправитель заявки и каталог живут на процесс, а не на запрос.
#   INPUTS: { app: Any - приложение с app.state, attribute: str - имя поля,
#             factory: Callable[[], Any] - создатель значения }
#   OUTPUTS: { Any - готовое значение }
#   SIDE_EFFECTS: [запоминает созданное значение в app.state]
# END_CONTRACT: cached_state
def cached_state(app: Any, attribute: str, factory: Callable[[], Any]) -> Any:
    """Значение из app.state, созданное не более одного раза."""
    value = getattr(app.state, attribute, _MISSING)
    if value is _MISSING:
        value = factory()
        setattr(app.state, attribute, value)
    return value


# START_CONTRACT: check_service
#   PURPOSE: Дать сервис проверки на процесс: клиент MCP берётся из app.state и один на приложение.
#   INPUTS: { app: Any - приложение с app.state }
#   OUTPUTS: { CheckService - сервис проверки }
#   SIDE_EFFECTS: [создаёт сервис и запоминает его в app.state]
# END_CONTRACT: check_service
def check_service(app: Any) -> CheckService:
    """Сервис проверки заявки, собранный один раз на процесс."""
    return cached_state(app, "check_service", lambda: CheckService(client=app.state.resolve_client()))


# START_CONTRACT: order_sender
#   PURPOSE: Дать отправитель заявок на процесс поверх того же сервиса проверки: иначе проверка
#     перед отправкой делала бы второй набор вызовов MCP.
#   INPUTS: { app: Any - приложение с app.state }
#   OUTPUTS: { OrderSender - отправитель заявок }
#   SIDE_EFFECTS: [создаёт отправитель и запоминает его в app.state]
# END_CONTRACT: order_sender
def order_sender(app: Any) -> OrderSender:
    """Отправитель заявок, собранный один раз на процесс."""
    return cached_state(app, "order_sender", lambda: OrderSender(check_service(app)))


# START_CONTRACT: llm_client
#   PURPOSE: Отдать клиента модели, создав его один раз лениво: адрес и модель берутся из окружения,
#     а значения из .env подмешиваются, потому что они не экспортируются в процесс.
#   INPUTS: { app: FastAPI - приложение с состоянием }
#   OUTPUTS: { LLMClient | None - клиент или None, если модель не настроена }
#   SIDE_EFFECTS: [чтение .env, создание httpx-клиента, запись в app.state]
# END_CONTRACT: llm_client
# START_CONTRACT: journal_store
#   PURPOSE: Дать хранилище журнала на процесс: путь, предел размера и число файлов из настроек.
#   INPUTS: { app: Any - приложение с app.state }
#   OUTPUTS: { JournalStore | None - хранилище или None, если журнал выключен }
#   SIDE_EFFECTS: [создаёт каталог журнала при первой записи]
# END_CONTRACT: journal_store
def journal_store(app: Any) -> JournalStore | None:
    """Хранилище журнала, собранное один раз из настроек процесса."""
    cached = getattr(app.state, "journal", None)
    if cached is not None:
        return cached
    # Настройки журнала читаются отдельно: журнал не должен требовать токен песочницы.
    settings = getattr(app.state, "settings", None)
    if settings is not None:
        path, enabled, max_bytes, keep_files = (
            settings.journal_path,
            settings.journal_enabled,
            settings.journal_max_bytes,
            settings.journal_keep_files,
        )
    else:
        journal = journal_settings_from_env(env_file=REPO_ROOT / ".env")
        path, enabled, max_bytes, keep_files = (
            journal.path,
            journal.enabled,
            journal.max_bytes,
            journal.keep_files,
        )
    if not enabled:
        return None
    store = JournalStore(path=path, max_bytes=max_bytes, keep_files=keep_files)
    app.state.journal = store
    return store


# Схема журнала: ответы проверяются так же, как ответы проверки и отправки.
JOURNAL_SCHEMA = "journal.schema.json"


# START_CONTRACT: validate_response
#   PURPOSE: Проверить ответ ручки схемой контракта: расхождение модели и схемы должно падать у нас,
#     а не уходить клиенту. Пять копий этого блока успели разойтись текстами, поэтому он один.
#   INPUTS: { payload: Mapping - ответ ручки, schema_name: str | None - файл схемы,
#             label: str - начало сообщения об ошибке }
#   OUTPUTS: { None - ответ соответствует схеме }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: validate_response
def validate_response(
    payload: Mapping[str, Any],
    schema_name: str | None = None,
    label: str = "Ответ не соответствует схеме контракта",
) -> None:
    """Проверка ответа схемой контракта: без имени схемы берётся схема /check."""
    try:
        validate_or_raise(dict(payload), load_schema(schema_name) if schema_name else None)
    except ContractViolation as error:
        raise InternalFailure(f"{label}: {error}") from error


def journal_export_enabled(app: Any) -> bool:
    """Выгрузка и сводка журнала по умолчанию выключены: они отдают историю действий."""
    settings = getattr(app.state, "settings", None)
    if settings is not None:
        return bool(settings.journal_export_enabled)
    return journal_settings_from_env(env_file=REPO_ROOT / ".env").export_enabled


def journal_session(http_request: Request) -> str | None:
    """Идентификатор сессии из заголовка: только безопасные символы, иначе None."""
    value = safe_session(http_request.headers.get("X-Session-Id"))
    return value or None


def record(action: str, step: str, before: dict[str, Any], after: dict[str, Any],
           http_request: Request, correlation_id: str | None) -> None:
    """Записать событие журнала; сбой записи не влияет на ответ клиенту."""
    store = journal_store(http_request.app)
    if store is None:
        return
    try:
        store.append(
            step=step,
            action=action,
            before=before,
            after=after,
            session_id=journal_session(http_request),
            correlation_id=correlation_id,
        )
    except Exception as error:  # noqa: BLE001 - журнал не вправе ломать обработку запроса
        log.warning("journal_record_failed", error=str(error))


def llm_client(app: Any) -> Any:
    """Клиент модели, собранный один раз лениво из окружения с подмешиванием .env."""
    def create() -> Any:
        env: dict[str, str] = dict(load_env_file(REPO_ROOT / ".env"))
        env.update(os.environ)
        return create_llm_client(
            base_url=env.get("LLM_BASE_URL"),
            model=env.get("LLM_MODEL"),
            # Разбор таймаута — в адаптере: опечатка в настройке не должна давать 500.
            timeout_seconds=parse_timeout(env.get("LLM_TIMEOUT")),
            api_key=env.get("LLM_API_KEY"),
        )

    return cached_state(app, "llm_client", create)


# START_CONTRACT: check
#   PURPOSE: Принять заявку, посчитать ответ сервисом и провалидировать его схемой.
#   INPUTS: { request: CheckRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { CheckResponse - ответ контракта }
#   SIDE_EFFECTS: [сетевые вызовы MCP через сервис]
# END_CONTRACT: check
@router.post("/check", response_model=CheckResponse)
async def check(request: CheckRequest, http_request: Request) -> CheckResponse:
    response = await check_service(http_request.app).check(request)

    record(
        action="проверка заявки",
        step="check",
        before={
            "ticker": request.instrument.ticker or "",
            "direction": request.direction,
            "quantity": request.quantity,
            "price": str(request.price or ""),
            "orderType": request.order_type,
        },
        after={
            "flags": ",".join(flag.id for flag in response.flags),
            "anomalies": ",".join(anomaly.kind for anomaly in response.anomalies),
            "latencyMs": response.latency_ms,
        },
        http_request=http_request,
        correlation_id=str(response.request_id),
    )

    validate_response(response.model_dump(by_alias=True, mode="json"))
    return response


# START_CONTRACT: narrative
#   PURPOSE: Отдать текст карточки по тем же параметрам заявки: числа считает сервис, текст собирает
#     оркестратор, ответ проверяется схемой контракта.
#   INPUTS: { request: CheckRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { NarrativeResponse - текст, признак деградации, источники и метрики }
#   SIDE_EFFECTS: [сетевые вызовы MCP и модели]
# END_CONTRACT: narrative
@router.post("/check/narrative", response_model=NarrativeResponse)
async def narrative(request: CheckRequest, http_request: Request) -> NarrativeResponse:
    # Проверка уже посчитана: интерфейс присылает её идентификатор заголовком X-Check-Id,
    # а кэш сверяет его с телом запроса, поэтому чужая заявка считается заново.
    service = check_service(http_request.app)
    cached = service.recall(http_request.headers.get("X-Check-Id"), request)
    result = await service.narrative(request, llm_client(http_request.app), response=cached)
    response = NarrativeResponse(
        contractVersion=1,
        requestId=result.request_id or str(uuid.uuid4()),
        text=result.text,
        degraded=result.degraded,
        reason=result.reason,
        sources=[NarrativeSource(**source) for source in result.sources],
        ttftMs=result.ttft_ms,
        elapsedMs=result.elapsed_ms,
    )
    validate_response(response.model_dump(by_alias=True, mode="json"))
    return response


# START_CONTRACT: narrative_stream
#   PURPOSE: Отдать текст карточки потоком: дельты по мере генерации, затем итоговый ответ.
#   INPUTS: { request: CheckRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { StreamingResponse - SSE: event delta, event done, event error }
#   SIDE_EFFECTS: [сетевые вызовы MCP и LLM]
# END_CONTRACT: narrative_stream
@router.post("/check/narrative/stream")
async def narrative_stream(request: CheckRequest, http_request: Request) -> StreamingResponse:
    """Текст карточки потоком: интерфейс показывает дельты до конца генерации.

    Формат — SSE: `event: delta` с куском текста, затем `event: done` с полным ответом
    контракта (он и заменяет накопленный текст), либо `event: error` с конвертом ошибки.
    Существующий `/check/narrative` не меняется: поток — дополнительная поверхность.
    """
    service = check_service(http_request.app)
    llm = llm_client(http_request.app)
    cached = service.recall(http_request.headers.get("X-Check-Id"), request)

    async def events() -> AsyncIterator[str]:
        queue: asyncio.Queue[tuple[str, Any] | None] = asyncio.Queue()

        async def on_delta(piece: str) -> None:
            if piece:
                await queue.put(("delta", piece))

        async def run() -> None:
            try:
                result = await service.narrative(request, llm, on_delta=on_delta, response=cached)
                response = NarrativeResponse(
                    contractVersion=1,
                    requestId=result.request_id or str(uuid.uuid4()),
                    text=result.text,
                    degraded=result.degraded,
                    reason=result.reason,
                    sources=[NarrativeSource(**source) for source in result.sources],
                    ttftMs=result.ttft_ms,
                    elapsedMs=result.elapsed_ms,
                )
                payload = response.model_dump(by_alias=True, mode="json")
                validate_response(payload)
                await queue.put(("done", payload))
            except ApiError as error:
                await queue.put(("error", error.envelope()))
            except Exception as error:  # noqa: BLE001 - поток обязан закрыться конвертом, а не обрывом
                log.warning("narrative_stream_failed", kind=type(error).__name__)
                await queue.put(
                    ("error", {"code": "INTERNAL", "message": "Текст карточки недоступен"})
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(run())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                kind, payload = item
                if kind == "delta":
                    body = json.dumps({"text": payload}, ensure_ascii=False)
                else:
                    body = json.dumps(payload, ensure_ascii=False)
                yield f"event: {kind}\ndata: {body}\n\n"
        finally:
            await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# START_CONTRACT: investigate
#   PURPOSE: Расследовать аномалию заявки: ответ с аномалиями, фактами, объяснением и деградацией.
#   INPUTS: { request: CheckRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { InvestigationResponse - ответ контракта }
#   SIDE_EFFECTS: [сетевые вызовы MCP и модели]
# END_CONTRACT: investigate
@router.post("/check/investigate", response_model=InvestigationResponse)
async def investigate(request: CheckRequest, http_request: Request) -> InvestigationResponse:
    service = check_service(http_request.app)
    # Проверка уже посчитана: расследование берёт её по X-Check-Id и не гоняет расчёт заново.
    cached = service.recall(http_request.headers.get("X-Check-Id"), request)
    check, result = await service.investigate(request, llm_client(http_request.app), response=cached)
    response = InvestigationResponse(
        contractVersion=1,
        requestId=check.request_id,
        anomalies=check.anomalies,
        facts=[
            InvestigationFact(
                tool=item.tool,
                at=item.at,
                arguments=dict(item.arguments),
                summary=item.summary,
            )
            for item in result.evidence
        ],
        text=result.text,
        degraded=result.degraded,
        reason=result.reason,
        sources=[NarrativeSource(**source) for source in result.sources],
        ttftMs=result.ttft_ms,
        elapsedMs=result.elapsed_ms,
    )
    validate_response(response.model_dump(by_alias=True, mode="json"))
    return response


# START_CONTRACT: investigate_stream
#   PURPOSE: Отдать объяснение аномалий потоком: дельты по мере генерации, затем готовый ответ.
#   INPUTS: { request: CheckRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { StreamingResponse - SSE: event delta, event done, event error }
#   SIDE_EFFECTS: [сетевые вызовы MCP и LLM]
# END_CONTRACT: investigate_stream
@router.post("/check/investigate/stream")
async def investigate_stream(request: CheckRequest, http_request: Request) -> StreamingResponse:
    """Объяснение аномалий потоком: блок «что могло повлиять» наполняется по мере генерации.

    Формат тот же, что у текста карточки: `event: delta`, затем `event: done` с полным
    ответом контракта либо `event: error` с конвертом. Существующий `/check/investigate`
    не меняется.
    """
    service = check_service(http_request.app)
    llm = llm_client(http_request.app)
    cached = service.recall(http_request.headers.get("X-Check-Id"), request)

    async def events() -> AsyncIterator[str]:
        queue: asyncio.Queue[tuple[str, Any] | None] = asyncio.Queue()

        async def on_delta(piece: str) -> None:
            if piece:
                await queue.put(("delta", piece))

        async def run() -> None:
            try:
                check, result = await service.investigate(
                    request, llm, response=cached, on_delta=on_delta
                )
                response = InvestigationResponse(
                    contractVersion=1,
                    requestId=check.request_id,
                    anomalies=check.anomalies,
                    facts=[
                        InvestigationFact(
                            tool=item.tool,
                            at=item.at,
                            arguments=dict(item.arguments),
                            summary=item.summary,
                        )
                        for item in result.evidence
                    ],
                    text=result.text,
                    degraded=result.degraded,
                    reason=result.reason,
                    sources=[NarrativeSource(**source) for source in result.sources],
                    ttftMs=result.ttft_ms,
                    elapsedMs=result.elapsed_ms,
                )
                payload = response.model_dump(by_alias=True, mode="json")
                validate_response(payload)
                await queue.put(("done", payload))
            except ApiError as error:
                await queue.put(("error", error.envelope()))
            except Exception as error:  # noqa: BLE001 - поток обязан закрыться конвертом
                log.warning("investigate_stream_failed", kind=type(error).__name__)
                await queue.put(
                    ("error", {"code": "INTERNAL", "message": "Расследование недоступно"})
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(run())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                kind, payload = item
                body = json.dumps(
                    {"text": payload} if kind == "delta" else payload, ensure_ascii=False
                )
                yield f"event: {kind}\ndata: {body}\n\n"
        finally:
            await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# START_CONTRACT: create_order
#   PURPOSE: Проверить и отправить заявку, вернув orderId и статус после валидации схемой.
#   INPUTS: { request: OrderRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { OrderResponse - ответ контракта }
#   SIDE_EFFECTS: [сетевые вызовы MCP, создание заявки в песочнице]
# END_CONTRACT: create_order
@router.post("/orders", response_model=OrderResponse)
async def create_order(request: OrderRequest, http_request: Request) -> OrderResponse:
    sender = order_sender(http_request.app)

    try:
        response = await sender.send(request)
    except (MCPTimeout, MCPUnavailable, MCPError) as error:
        raise to_api_error(error, label="Заявка не отправлена") from error

    record(
        action="отправка заявки",
        step="order_sent",
        before={
            "ticker": request.instrument.ticker or "",
            "direction": request.direction,
            "quantity": request.quantity,
            "price": str(request.price or ""),
        },
        after={
            "orderId": response.order_id,
            "status": response.status,
        },
        http_request=http_request,
        correlation_id=response.order_id,
    )

    validate_response(
        response.model_dump(by_alias=True, mode="json"),
        ORDER_SCHEMA,
        "Ответ не соответствует схеме отправки",
    )
    return response


# START_CONTRACT: list_accounts
#   PURPOSE: Отдать счета песочницы для выбора в форме, не раскрывая токен браузеру.
#   INPUTS: { http_request: Request - запрос с app.state }
#   OUTPUTS: { list[dict[str, str]] - id, name, type, status }
#   SIDE_EFFECTS: [сетевой вызов MCP]
# END_CONTRACT: list_accounts
# START_CONTRACT: journal_event
#   PURPOSE: Принять событие журнала от клиента: выбор альтернативы и просмотр статуса знает
#     только интерфейс, поэтому эти шаги приходят отдельным маршрутом.
#   INPUTS: { request: JournalEventRequest - шаг, действие и параметры,
#             http_request: Request - запрос с заголовком сессии }
#   OUTPUTS: { JournalEventResponse - записали ли и в какую сессию }
#   SIDE_EFFECTS: [пишет строку в журнал]
# END_CONTRACT: journal_event
@router.post("/journal/events", response_model=JournalEventResponse)
async def journal_event(request: JournalEventRequest, http_request: Request) -> JournalEventResponse:
    session = journal_session(http_request) or "unknown"
    store = journal_store(http_request.app)
    if store is None:
        answer = JournalEventResponse(recorded=False, sessionId=session, reason="disabled")
        validate_response(
            answer.model_dump(by_alias=True, mode="json"),
            JOURNAL_SCHEMA,
            "Ответ журнала не соответствует схеме контракта",
        )
        return answer
    outcome = store.append_with_reason(
        step=request.step,
        action=request.action,
        before=request.before,
        after=request.after,
        session_id=journal_session(http_request),
        event_id=request.event_id,
    )
    if outcome.event is None:
        # Причина машинная: duplicate — уже записано, failed — повтори, too_large — событие отброшено.
        answer = JournalEventResponse(
            recorded=False, sessionId=session, reason=outcome.reason or "failed"
        )
    else:
        answer = JournalEventResponse(
            recorded=True, sessionId=outcome.event["sessionId"], seq=outcome.event["seq"]
        )
    validate_response(
        answer.model_dump(by_alias=True, mode="json"),
        JOURNAL_SCHEMA,
        "Ответ журнала не соответствует схеме контракта",
    )
    return answer


# START_CONTRACT: journal_export
#   PURPOSE: Отдать журнал таблицей CSV для разбора человеком.
#   INPUTS: { http_request: Request - запрос с app.state }
#   OUTPUTS: { Response - CSV с меткой порядка байтов }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: journal_export
@router.get("/journal/export.csv")
async def journal_export(http_request: Request) -> Response:
    if not journal_export_enabled(http_request.app):
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "JOURNAL_EXPORT_DISABLED",
                               "message": "Выгрузка журнала выключена.", "details": None}},
        )
    store = journal_store(http_request.app)
    events = store.read() if store is not None else ()
    # Метка порядка байтов нужна Excel: без неё он читает UTF-8 как системную кодировку.
    return Response(content="\ufeff" + to_csv(events), media_type="text/csv; charset=utf-8")


# START_CONTRACT: journal_report
#   PURPOSE: Показать сводку по журналу и целостность цепочки хешей.
#   INPUTS: { http_request: Request - запрос с app.state }
#   OUTPUTS: { dict - сессии, изменившие решение, доля и проверка целостности }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: journal_report
@router.get("/journal/summary")
async def journal_report(http_request: Request) -> Response:
    if not journal_export_enabled(http_request.app):
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "JOURNAL_EXPORT_DISABLED",
                               "message": "Сводка журнала выключена.", "details": None}},
        )
    store = journal_store(http_request.app)
    events = store.read() if store is not None else ()
    result = journal_summary(events)
    result["integrity"] = (
        verify_file(store.path)
        if store is not None
        else {"ok": True, "brokenAt": None, "events": 0, "anchored": False, "reason": None}
    )
    validate_response(result, JOURNAL_SCHEMA, "Ответ журнала не соответствует схеме контракта")
    return JSONResponse(content=result)


@router.get("/accounts")
async def list_accounts(http_request: Request) -> list[dict[str, str]]:
    client = http_request.app.state.resolve_client()
    try:
        result = await client.call_tool("invest_list_accounts", {})
    except (MCPTimeout, MCPUnavailable, MCPError) as error:
        raise to_api_error(error, label="Счета не загрузились") from error
    accounts = result.data.get("accounts") or []
    return [
        {
            "id": str(item.get("id") or ""),
            "name": str(item.get("name") or item.get("type") or "Счёт"),
            "type": str(item.get("type") or ""),
            "status": str(item.get("status") or ""),
        }
        for item in accounts
        if item.get("id")
    ]


# Схема каталога: ответы новых ручек проверяются так же, как ответы проверки и отправки.
INSTRUMENTS_SCHEMA = "instruments.schema.json"
INSTRUMENT_KINDS = ("share", "etf", "bond")
DEFAULT_INSTRUMENTS_LIMIT = 20
MAX_INSTRUMENTS_LIMIT = 50
# Строка поиска — это ещё и ключ кэша каталога (`_searches`), поэтому её длина ограничена:
# тикер или имя бумаги много короче 64 символов, а неограниченный ключ даёт неограниченный рост
# памяти на публичном адресе. Всё длиннее — 422 INVALID_REQUEST нашим конвертом ошибок.
MAX_INSTRUMENTS_QUERY_LENGTH = 64


# START_CONTRACT: instrument_summary_payload
#   PURPOSE: Переложить строку каталога в поля JSON-контракта каталога.
#   INPUTS: { summary: InstrumentSummary - строка каталога }
#   OUTPUTS: { dict - поля ответа списка }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: instrument_summary_payload
def instrument_summary_payload(summary: InstrumentSummary) -> dict[str, Any]:
    return {
        "ticker": summary.ticker,
        "classCode": summary.class_code,
        "instrumentUid": summary.instrument_uid,
        "name": summary.name,
        "kind": summary.kind,
        "lotSize": summary.lot_size,
        "currency": summary.currency,
        "forQualInvestor": summary.for_qual_investor,
        "weekend": summary.weekend,
    }


# START_CONTRACT: instrument_card_payload
#   PURPOSE: Переложить карточку инструмента в поля JSON-контракта каталога.
#   INPUTS: { card: InstrumentCard - карточка инструмента }
#   OUTPUTS: { dict - поля ответа карточки }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: instrument_card_payload
def instrument_card_payload(card: InstrumentCard) -> dict[str, Any]:
    return {
        "ticker": card.ticker,
        "classCode": card.class_code,
        "instrumentUid": card.instrument_uid,
        "name": card.name,
        "kind": card.kind,
        "lotSize": card.lot_size,
        "tickSize": card.tick_size,
        "currency": card.currency,
        "tradingStatus": card.trading_status,
        "apiTradeAvailable": card.api_trade_available,
        "forQualInvestor": card.for_qual_investor,
        "weekend": card.weekend,
    }


# START_CONTRACT: instruments_budget
#   PURPOSE: Дать бюджет сервиса инструментов на процесс: значения приходят из настроек,
#     а не из кода ручки.
#   INPUTS: { app: Any - приложение с app.state }
#   OUTPUTS: { InstrumentsBudget - счётчик на процесс }
#   SIDE_EFFECTS: [запоминает бюджет в app.state]
# END_CONTRACT: instruments_budget
def instruments_budget(app: Any) -> InstrumentsBudget:
    cached = getattr(app.state, "instruments_budget", None)
    if cached is not None:
        return cached
    settings = getattr(app.state, "settings", None)
    if settings is None:
        settings = app.state.resolve_settings()
    budget = InstrumentsBudget(
        per_minute=settings.instruments_per_minute,
        search_per_minute=settings.instruments_search_per_minute,
    )
    app.state.instruments_budget = budget
    return budget


# START_CONTRACT: instrument_catalog
#   PURPOSE: Дать каталог инструментов на процесс: клиент MCP создаётся лениво, бюджет общий.
#   INPUTS: { app: Any - приложение с app.state }
#   OUTPUTS: { InstrumentCatalog - каталог }
#   SIDE_EFFECTS: [создаёт клиент MCP и бюджет при первом обращении, пишет в app.state]
# END_CONTRACT: instrument_catalog
def instrument_catalog(app: Any) -> InstrumentCatalog:
    """Каталог инструментов, собранный один раз на процесс."""
    return cached_state(
        app, "instrument_catalog", lambda: InstrumentCatalog(call=app.state.resolve_client())
    )


# START_CONTRACT: instruments_error
#   PURPOSE: Перевести доменную ошибку каталога в код контракта, не выдумывая новых тел ответа.
#   INPUTS: { error: Exception - ошибка каталога или MCP }
#   OUTPUTS: { ApiError - ошибка HTTP-слоя }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: instruments_error
def instruments_error(error: Exception) -> ApiError:
    if isinstance(error, InstrumentsBudgetExhausted):
        return InstrumentsBudgetExhaustedError(error.retry_after)
    if isinstance(error, InstrumentNotTradable):
        return InstrumentNotTradableError(str(error))
    if isinstance(error, InstrumentNotFound):
        return InstrumentMissing(str(error))
    if isinstance(error, MCPTimeout):
        return to_api_error(error, label="Каталог не ответил")
    if isinstance(error, (MCPUnavailable, MCPError)):
        return to_api_error(error, label="Каталог недоступен")
    return to_api_error(error, label="Каталог")


# Ручки каталога: GET /v1/instruments и GET /v1/instruments/{uid}; префикс /v1 добавляет create_app.
# START_CONTRACT: list_instruments
#   PURPOSE: Отдать список бумаг: поиск по запросу, а на пустом запросе — избранное клиента.
#   INPUTS: { http_request: Request - запрос с app.state, query: str - строка поиска,
#             kinds: list - повторяемый класс, limit: int - предел выдачи }
#   OUTPUTS: { dict - ответ контракта каталога }
#   SIDE_EFFECTS: [сетевые вызовы MCP, расход бюджета сервиса инструментов]
# END_CONTRACT: list_instruments
@router.get("/instruments")
async def list_instruments(
    http_request: Request,
    query: str = Query(default="", max_length=MAX_INSTRUMENTS_QUERY_LENGTH),
    kinds: list[Literal["share", "etf", "bond"]] | None = Query(default=None),
    limit: int = Query(default=DEFAULT_INSTRUMENTS_LIMIT, ge=1, le=MAX_INSTRUMENTS_LIMIT),
) -> dict[str, Any]:
    catalog = instrument_catalog(http_request.app)
    selected = tuple(kinds) if kinds else INSTRUMENT_KINDS
    try:
        if query.strip():
            found = await catalog.search(query, selected, limit)
        else:
            found = await catalog.favorites(limit)
    except (InstrumentNotFound, InstrumentNotTradable, InstrumentsBudgetExhausted, MCPError) as error:
        raise instruments_error(error) from error
    payload = {"contractVersion": 1, "items": [instrument_summary_payload(item) for item in found]}
    validate_response(payload, INSTRUMENTS_SCHEMA, "Ответ каталога не соответствует схеме контракта")
    return payload


# START_CONTRACT: instrument_card
#   PURPOSE: Отдать карточку инструмента по uid: лотность, шаг цены, валюту и торговый статус.
#   INPUTS: { http_request: Request - запрос с app.state, uid: str - идентификатор инструмента }
#   OUTPUTS: { dict - ответ контракта каталога }
#   SIDE_EFFECTS: [сетевые вызовы MCP, расход бюджета сервиса инструментов]
# END_CONTRACT: instrument_card
@router.get("/instruments/{uid}")
async def instrument_card(http_request: Request, uid: str) -> dict[str, Any]:
    catalog = instrument_catalog(http_request.app)
    try:
        card = await catalog.card(uid)
    except (InstrumentNotFound, InstrumentNotTradable, InstrumentsBudgetExhausted, MCPError) as error:
        raise instruments_error(error) from error
    payload = {"contractVersion": 1, "instrument": instrument_card_payload(card)}
    validate_response(payload, INSTRUMENTS_SCHEMA, "Ответ каталога не соответствует схеме контракта")
    return payload



# START_CONTRACT: api_error_handler
#   PURPOSE: Превратить ApiError в JSON-конверт с кодом, сообщением и HTTP-статусом из контракта.
#   INPUTS: { http_request: Request, error: ApiError }
#   OUTPUTS: { JSONResponse - конверт ошибки }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: api_error_handler
async def api_error_handler(http_request: Request, error: ApiError) -> JSONResponse:
    # Заголовки необязательны: 429 каталога отдаёт Retry-After, остальные коды — ничего лишнего.
    return JSONResponse(status_code=error.status, content=error.envelope(), headers=error.headers)


async def validation_error_handler(http_request: Request, error: RequestValidationError) -> JSONResponse:
    details: dict[str, Any] = {"issues": [str(item.get("msg")) for item in error.errors()]}
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "INVALID_REQUEST", "message": "Заявка не прошла валидацию.", "details": details}},
    )


async def unexpected_error_handler(http_request: Request, error: Exception) -> JSONResponse:
    """Не отдавать голый Internal Server Error: контракт должен сохраняться и на непредвиденном сбое."""
    structlog.get_logger("http").exception("unhandled_error", path=http_request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "INTERNAL",
                "message": "Внутренняя ошибка сервиса.",
                "details": None,
            }
        },
    )
