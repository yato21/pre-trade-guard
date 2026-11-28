# START_MODULE_CONTRACT
#   PURPOSE: HTTP-слой: POST /check и POST /orders, разбор моделей, маппинг ошибок, проверка ответов схемой.
#   SCOPE: Роуты, обработчики исключений, проверка схем перед отправкой. Расчёты — M-CHECK-SERVICE, отправка — M-ORDER-SEND.
#   DEPENDS: M-CHECK-SERVICE, M-ORDER-SEND, M-CHECK-API
#   LINKS: M-CHECK-API, M-ORDER-SEND, V-M-CHECK-API, V-M-ORDER-SEND
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   router - маршруты API
#   check - POST /check
#   narrative - POST /check/narrative: текст карточки поверх посчитанных чисел
#   investigate - POST /check/investigate: расследование аномалии заявки
#   llm_client - ленивый клиент модели из окружения и .env
#   create_order - POST /orders
#   list_accounts - GET /accounts
#   journal_store - хранилище журнала на процесс из настроек
#   journal_export_enabled - выключена ли выгрузка журнала (по умолчанию выключена)
#   journal_session - идентификатор сессии из заголовка
#   record - записать событие журнала, не ломая ответ клиенту
#   JOURNAL_SCHEMA - файл схемы контракта журнала
#   validate_journal_response - проверить ответ журнала схемой
#   journal_event - POST /journal/events: событие от клиента
#   journal_export - GET /journal/export.csv: журнал таблицей
#   journal_report - GET /journal/summary: сводка и целостность цепочки
#   api_error_handler - ApiError в конверт ошибки с кодом и статусом
#   validation_error_handler - ValidationError в INVALID_REQUEST 422
#   unexpected_error_handler - непредвиденная ошибка в конверт INTERNAL 500
# END_MODULE_MAP
"""HTTP-слой /check.

Ответ проверяется схемой контракта до отправки: расхождение модели и схемы — это 500 INTERNAL,
а не тихая отправка неверного тела. Ошибки MCP, инструмента и квалификации маппятся в коды спеки.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import os
import uuid

import structlog

from app.api.contract_schema import ContractViolation, load_schema, validate_or_raise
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
from app.orders.send import ORDER_SCHEMA, OrderRequest, OrderResponse, OrderSender
from app.service.check_service import CheckService
from app.llm.client import create_llm_client, parse_timeout
from app.config import REPO_ROOT, journal_settings_from_env, load_env_file
from app.mcp.client import MCPError, MCPTimeout, MCPUnavailable
from app.service.errors import ApiError, InternalFailure, McpDown, McpTimedOut

router = APIRouter()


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


# START_CONTRACT: validate_journal_response
#   PURPOSE: Проверить ответ журнала схемой: расхождение должно падать у нас, а не уходить клиенту.
#   INPUTS: { payload: Mapping - ответ маршрута журнала }
#   OUTPUTS: { None - ответ соответствует схеме }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: validate_journal_response
def validate_journal_response(payload: Mapping[str, Any]) -> None:
    """Проверка ответа журнала схемой контракта."""
    try:
        validate_or_raise(dict(payload), load_schema(JOURNAL_SCHEMA))
    except ContractViolation as error:
        raise InternalFailure(f"Ответ журнала не соответствует схеме контракта: {error}") from error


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
    if hasattr(app.state, "llm_client"):
        return app.state.llm_client
    env: dict[str, str] = dict(load_env_file(REPO_ROOT / ".env"))
    env.update(os.environ)
    client = create_llm_client(
        base_url=env.get("LLM_BASE_URL"),
        model=env.get("LLM_MODEL"),
        # Разбор таймаута — в адаптере: опечатка в настройке не должна давать 500.
        timeout_seconds=parse_timeout(env.get("LLM_TIMEOUT")),
        api_key=env.get("LLM_API_KEY"),
    )
    app.state.llm_client = client
    return client


# START_CONTRACT: check
#   PURPOSE: Принять заявку, посчитать ответ сервисом и провалидировать его схемой.
#   INPUTS: { request: CheckRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { CheckResponse - ответ контракта }
#   SIDE_EFFECTS: [сетевые вызовы MCP через сервис]
# END_CONTRACT: check
@router.post("/check", response_model=CheckResponse)
async def check(request: CheckRequest, http_request: Request) -> CheckResponse:
    service: CheckService = getattr(http_request.app.state, "check_service", None)
    if service is None:
        service = CheckService(client=http_request.app.state.resolve_client())

    response = await service.check(request)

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

    try:
        validate_or_raise(response.model_dump(by_alias=True, mode="json"))
    except ContractViolation as error:
        raise InternalFailure(f"Ответ не соответствует схеме контракта: {error}") from error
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
    service: CheckService = getattr(http_request.app.state, "check_service", None)
    if service is None:
        service = CheckService(client=http_request.app.state.resolve_client())

    result = await service.narrative(request, llm_client(http_request.app))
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
    try:
        validate_or_raise(response.model_dump(by_alias=True, mode="json"))
    except ContractViolation as error:
        raise InternalFailure(f"Ответ не соответствует схеме контракта: {error}") from error
    return response


# START_CONTRACT: investigate
#   PURPOSE: Расследовать аномалию заявки: ответ с аномалиями, фактами, объяснением и деградацией.
#   INPUTS: { request: CheckRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { InvestigationResponse - ответ контракта }
#   SIDE_EFFECTS: [сетевые вызовы MCP и модели]
# END_CONTRACT: investigate
@router.post("/check/investigate", response_model=InvestigationResponse)
async def investigate(request: CheckRequest, http_request: Request) -> InvestigationResponse:
    service: CheckService = getattr(http_request.app.state, "check_service", None)
    if service is None:
        service = CheckService(client=http_request.app.state.resolve_client())

    check, result = await service.investigate(request, llm_client(http_request.app))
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
    try:
        validate_or_raise(response.model_dump(by_alias=True, mode="json"))
    except ContractViolation as error:
        raise InternalFailure(f"Ответ не соответствует схеме контракта: {error}") from error
    return response


# START_CONTRACT: create_order
#   PURPOSE: Проверить и отправить заявку, вернув orderId и статус после валидации схемой.
#   INPUTS: { request: OrderRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { OrderResponse - ответ контракта }
#   SIDE_EFFECTS: [сетевые вызовы MCP, создание заявки в песочнице]
# END_CONTRACT: create_order
@router.post("/orders", response_model=OrderResponse)
async def create_order(request: OrderRequest, http_request: Request) -> OrderResponse:
    sender: OrderSender | None = getattr(http_request.app.state, "order_sender", None)
    if sender is None:
        service: CheckService = getattr(http_request.app.state, "check_service", None)
        if service is None:
            service = CheckService(client=http_request.app.state.resolve_client())
        sender = OrderSender(service)
        http_request.app.state.order_sender = sender

    response = await sender.send(request)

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

    try:
        validate_or_raise(response.model_dump(by_alias=True, mode="json"), load_schema(ORDER_SCHEMA))
    except ContractViolation as error:
        raise InternalFailure(f"Ответ не соответствует схеме отправки: {error}") from error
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
        validate_journal_response(answer.model_dump(by_alias=True, mode="json"))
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
    validate_journal_response(answer.model_dump(by_alias=True, mode="json"))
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
    validate_journal_response(result)
    return JSONResponse(content=result)


@router.get("/accounts")
async def list_accounts(http_request: Request) -> list[dict[str, str]]:
    client = http_request.app.state.resolve_client()
    try:
        result = await client.call_tool("invest_list_accounts", {})
    except MCPTimeout as error:
        raise McpTimedOut(f"Счета не загрузились: {error}") from error
    except (MCPUnavailable, MCPError) as error:
        raise McpDown(f"Счета не загрузились: {error}") from error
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


# START_CONTRACT: api_error_handler
#   PURPOSE: Превратить ApiError в JSON-конверт с кодом, сообщением и HTTP-статусом из контракта.
#   INPUTS: { http_request: Request, error: ApiError }
#   OUTPUTS: { JSONResponse - конверт ошибки }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: api_error_handler
async def api_error_handler(http_request: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(status_code=error.status, content=error.envelope())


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
