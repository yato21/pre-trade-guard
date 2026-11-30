# START_MODULE_CONTRACT
#   PURPOSE: Фабрика FastAPI-приложения: JSON-логи, /health и замер времени запроса.
#   SCOPE: Только сборка приложения и сквозная latency-запись. Расчёты и контракт /check — в других модулях.
#   DEPENDS: none
#   LINKS: M-CHECK-API, V-M-CHECK-API
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   create_app - собрать приложение FastAPI: /v1, устаревшие адреса, CORS из окружения
#   app - экземпляр приложения для ASGI
#   log - логгер http-слоя
#   resolve_cors_origins - origin для CORS: из настроек либо из окружения
#   budget_exhausted_handler - исчерпанный бюджет сервиса инструментов в 429 с Retry-After
# END_MODULE_MAP
"""Точка сборки приложения.

`create_app()` не читает окружение: без `SANDBOX_TOKEN` приложение поднимается, /health отвечает,
а настройки запрашиваются лениво при первом обращении к /check. Иначе проверка каркаса зависела бы
от секретов.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import structlog

from app import __version__
from app.api.routes import (
    api_error_handler,
    instruments_budget,
    router as api_router,
    unexpected_error_handler,
    validation_error_handler,
)
from app.config import REPO_ROOT, Settings, load_env_file, parse_cors_origins
from app.logging_setup import configure_logging, get_logger
from app.mcp.budget import InstrumentsBudgetExhausted
from app.mcp.client import MCPClient
from app.service.errors import ApiError, InstrumentsBudgetExhaustedError

log = get_logger("http")


# START_CONTRACT: resolve_cors_origins
#   PURPOSE: Взять список origin из готовых настроек, иначе из окружения и .env; токен не нужен.
#   INPUTS: { settings: Settings | None - настройки, если уже собраны }
#   OUTPUTS: { tuple[str, ...] - origin; пустой список означает «CORS выключен» }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: resolve_cors_origins
def resolve_cors_origins(settings: Settings | None) -> tuple[str, ...]:
    """Origin для CORS: из настроек либо из окружения с .env."""
    if settings is not None:
        return settings.cors_origins
    merged = load_env_file(REPO_ROOT / ".env")
    merged.update(os.environ)
    return parse_cors_origins(merged.get("CORS_ORIGINS"))


# START_CONTRACT: budget_exhausted_handler
#   PURPOSE: Исчерпанный бюджет сервиса инструментов отдать нашим 429 с Retry-After, а не 500.
#   INPUTS: { http_request: Request - запрос, error: InstrumentsBudgetExhausted - доменная ошибка бюджета }
#   OUTPUTS: { JSONResponse - конверт ошибки INSTRUMENTS_BUDGET_EXHAUSTED }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: budget_exhausted_handler
async def budget_exhausted_handler(
    http_request: Request, error: InstrumentsBudgetExhausted
) -> JSONResponse:
    """Отказ бюджета на любом маршруте (в том числе /check) — контрактный 429, а не внутренняя ошибка."""
    api_error = InstrumentsBudgetExhaustedError(error.retry_after)
    return JSONResponse(
        status_code=api_error.status, content=api_error.envelope(), headers=api_error.headers
    )


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Закрыть MCP-клиент при остановке приложения."""
    try:
        yield
    finally:
        client = app.state.client
        if client is not None:
            await client.close()
            app.state.client = None


# START_CONTRACT: create_app
#   PURPOSE: Собрать приложение: JSON-логи, /health, middleware с latencyMs, ленивые настройки.
#   INPUTS: { settings: Settings | None - готовые настройки, иначе .env и окружение при первом запросе }
#   OUTPUTS: { FastAPI - приложение }
#   SIDE_EFFECTS: [настраивает structlog глобально, закрывает MCP-клиент при остановке]
# END_CONTRACT: create_app
def create_app(settings: Settings | None = None) -> FastAPI:
    configure_logging()
    app = FastAPI(
        title="Pre-trade guard",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        lifespan=_lifespan,
    )
    app.state.settings = settings

    def resolve_settings() -> Settings:
        """Ленивое чтение окружения: /health не должен требовать токен."""
        if app.state.settings is None:
            app.state.settings = Settings.from_env(env_file=REPO_ROOT / ".env")
        return app.state.settings

    app.state.resolve_settings = resolve_settings
    app.state.client = None

    def resolve_client() -> MCPClient:
        """Одна MCP-сессия на процесс: клиент создаётся при первом /check и живёт до остановки.

        Бюджет сервиса инструментов — тот же экземпляр, что у каталога: проверка и поиск
        расходуют один лимит, а не два независимых счётчика.
        """
        if app.state.client is None:
            app.state.client = MCPClient(resolve_settings(), budget=instruments_budget(app))
        return app.state.client

    app.state.resolve_client = resolve_client

    # Версия в пути: внешний клиент закрепляется за /v1, прежние адреса живут как устаревшие.
    app.include_router(api_router, prefix="/v1")
    app.include_router(api_router, deprecated=True)

    # CORS читаем без токена MCP: интерфейс может открываться с другого origin,
    # а токен нужен только для обращений к песочнице.
    cors_origins = resolve_cors_origins(settings)
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_origins),
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["*"],
        )
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(InstrumentsBudgetExhausted, budget_exhausted_handler)
    app.add_exception_handler(Exception, unexpected_error_handler)

    @app.middleware("http")
    async def latency_middleware(request: Request, call_next: Any):
        # Сквозная корреляция: интерфейс присылает X-Request-Id на запрос и X-Check-Id на текст
        # карточки. Идентификатор попадает в каждую запись этого запроса (включая MCP и модель)
        # и возвращается заголовком, чтобы браузерный прогон склеивался с серверным логом.
        cid = (request.headers.get("X-Request-Id") or "").strip() or uuid.uuid4().hex
        check_id = (request.headers.get("X-Check-Id") or "").strip() or None
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(cid=cid, checkId=check_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            latency_ms = round((time.perf_counter() - started) * 1000, 3)
            response.headers["X-Latency-Ms"] = f"{latency_ms}"
            response.headers["X-Request-Id"] = cid
            log.info(
                "http_request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                latencyMs=latency_ms,
            )
            return response
        finally:
            structlog.contextvars.clear_contextvars()

    # START_CONTRACT: health
    #   PURPOSE: Сообщить, что процесс жив; токен и MCP не требуются.
    #   INPUTS: {}
    #   OUTPUTS: { dict[str, str] - status ok и версия }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: health
    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": app.version}

    return app


app = create_app()
