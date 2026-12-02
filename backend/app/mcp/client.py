# START_MODULE_CONTRACT
#   PURPOSE: Асинхронный клиент T-Invest MCP: одна сессия на процесс, вызовы по имени, кэш и журнал источников.
#   SCOPE: Транспорт, разбор JSON и SSE, повторы сетевых ошибок, TTL-кэш, список фактических вызовов.
#           Нормализация рыночных данных — в M-MARKET-SNAPSHOT и M-ACCOUNT-SNAPSHOT.
#   DEPENDS: none
#   LINKS: M-MCP-CLIENT, V-M-MCP-CLIENT
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   MCPClient - клиент MCP с одной инициализацией на процесс
#   call_with_source - вызов инструмента с записью источника
#   MCPClient.call_tool - вызвать инструмент, списав бюджет сервиса инструментов, и записать источник
#   INSTRUMENT_SERVICE_PREFIXES - методы сервиса инструментов, чьи вызовы тратят бюджет
#   ToolResult - данные ответа и признак попадания в кэш
#   TTLCache - кэш в памяти процесса по ключу инструмент плюс аргументы
#   TTL_BY_TOOL - TTL в секундах по имени инструмента из раздела Thresholds
#   DEFAULT_TTL_SECONDS - TTL для инструмента без явного значения
#   MAX_NETWORK_RETRIES - предел повторов сетевых ошибок
#   MAX_THROTTLE_RETRIES - предел повторов при ответе 429
#   THROTTLE_BACKOFF_SECONDS - пауза по умолчанию перед повтором после 429
#   MCPThrottled - сервер ограничил частоту запросов
#   PROTOCOL_VERSION - версия протокола MCP для initialize
#   MCPError - ошибка протокола или инструмента
#   MCPToolError - инструмент вернул isError с кодом причины (NOT_FOUND и другие)
#   MCPTimeout - таймаут вызова
#   MCPUnavailable - недоступность транспорта
# END_MODULE_MAP
"""Клиент MCP песочницы T-Invest.

Одна инициализация на процесс: `initialize` плюс `notifications/initialized` отправляются лениво
при первом вызове инструмента. Ответы бывают и обычным JSON, и потоком SSE — разбираются оба вида.
Секрет живёт только в заголовке Authorization и в сообщения об ошибке не попадает.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping

import httpx

from app.clock import utc_now_iso
from app.config import Settings
from app import __version__
from app.mcp.budget import CHECK, InstrumentsBudget

PROTOCOL_VERSION = "2024-11-05"

# Префиксы методов сервиса инструментов T-Invest: лимит брокера (100 REST-запросов в минуту)
# считается суммарно по ним и по всем счетам, поэтому бюджет списывает любой такой вызов,
# а не только поиск бумаги.
INSTRUMENT_SERVICE_PREFIXES: tuple[str, ...] = ("invest_get_", "invest_find_", "invest_list_")

# TTL из раздела Thresholds спеки C-001-R2, в секундах.
TTL_BY_TOOL: dict[str, float] = {
    "invest_get_orderbook": 1.0,
    "invest_get_last_trades": 5.0,
    "invest_get_candles": 300.0,
    "invest_get_risk_rates": 300.0,
    "invest_get_share": 3600.0,
    "invest_get_bond": 3600.0,
    "invest_get_asset": 3600.0,
    "invest_get_brand": 3600.0,
    "invest_get_dividends": 3600.0,
    "invest_get_bond_events": 3600.0,
    "invest_get_user_info": 300.0,
    "invest_get_portfolio": 5.0,
    "invest_get_broker_account_margin": 5.0,
    "invest_get_order_price": 5.0,
    "invest_get_trading_statuses": 5.0,
}

DEFAULT_TTL_SECONDS = 5.0
MAX_NETWORK_RETRIES = 2
MAX_THROTTLE_RETRIES = 2
THROTTLE_BACKOFF_SECONDS = 1.0


class MCPError(RuntimeError):
    """Базовая ошибка MCP: сообщение называет инструмент, но не содержит токен."""


class MCPToolError(MCPError):
    """Инструмент ответил isError: код причины (NOT_FOUND, INVALID_ARGUMENT) отделён от текста.

    Код нужен вызывающему: «бумага не найдена» — это 404, а не недоступность сервиса (503).
    """

    def __init__(self, tool: str, kind: str | None, message: str) -> None:
        super().__init__(f"Инструмент {tool} вернул isError: {message}")
        self.tool = tool
        self.kind = (kind or "").upper()


class MCPTimeout(MCPError):
    """MCP не ответил за отведённое время."""


class MCPUnavailable(MCPError):
    """MCP недоступен: сеть, соединение или ответ сервера 5xx."""


class MCPThrottled(MCPError):
    """Сервер ответил 429: превышен лимит запросов, нужен повтор с паузой."""

    def __init__(self, message: str, retry_after: float = THROTTLE_BACKOFF_SECONDS) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _tool_error_kind(reason: str) -> tuple[str | None, str]:
    """Код и текст причины из тела isError: {"type": "NOT_FOUND", "message": ...}."""
    try:
        payload = json.loads(reason)
    except (json.JSONDecodeError, TypeError):
        return None, reason
    if not isinstance(payload, Mapping):
        return None, reason
    kind = payload.get("type")
    detail = payload.get("message") or payload.get("hint") or reason
    return (str(kind) if kind else None), str(detail)


# START_CONTRACT: ToolResult
#   PURPOSE: Результат вызова инструмента вместе с признаком кэша и временем записи.
#   INPUTS: { tool: str - имя инструмента, data: dict - разобранный ответ, cached: bool, at: str - ISO-8601 UTC }
#   OUTPUTS: { ToolResult - результат вызова }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: ToolResult
@dataclass(frozen=True)
class ToolResult:
    tool: str
    data: dict[str, Any]
    cached: bool
    at: str


# START_CONTRACT: TTLCache
#   PURPOSE: Хранить ответы MCP в памяти процесса и отдавать их, пока не истёк TTL инструмента.
#   INPUTS: { clock: Callable[[], float] - источник монотонного времени }
#   OUTPUTS: { TTLCache - кэш }
#   SIDE_EFFECTS: [хранит данные в памяти процесса]
# END_CONTRACT: TTLCache
class TTLCache:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._items: dict[str, tuple[float, dict[str, Any]]] = {}

    def get(self, key: str, ttl_seconds: float) -> dict[str, Any] | None:
        entry = self._items.get(key)
        if entry is None:
            return None
        stored_at, payload = entry
        if self._clock() - stored_at >= ttl_seconds:
            self._items.pop(key, None)
            return None
        return payload

    def put(self, key: str, payload: dict[str, Any]) -> None:
        self._items[key] = (self._clock(), payload)


# START_CONTRACT: MCPClient
#   PURPOSE: Одна сессия MCP на процесс: initialize, tools/call, кэш и журнал источников.
#   INPUTS: { settings: Settings - токен, адрес, бандл TLS, таймаут; transport: httpx.AsyncBaseTransport | None - подмена транспорта в тестах;
#             budget: InstrumentsBudget | None - общий счётчик сервиса инструментов, без него счёт не ведётся }
#   OUTPUTS: { MCPClient - клиент }
#   SIDE_EFFECTS: [держит httpx.AsyncClient и кэш в памяти, пишет журнал вызовов]
# END_CONTRACT: MCPClient
# START_CONTRACT: call_with_source
#   PURPOSE: Вызвать инструмент и записать источник: одна запись источника для всех путей проверки.
#   INPUTS: { client: MCPClient - клиент, tool: str - имя инструмента, arguments: Mapping - аргументы,
#             sources: list - журнал вызовов снимка }
#   OUTPUTS: { dict - данные ответа }
#   SIDE_EFFECTS: [сетевой вызов MCP, дописывает источник]
# END_CONTRACT: call_with_source
async def call_with_source(
    client: "MCPClient",
    tool: str,
    arguments: Mapping[str, Any],
    sources: list[Mapping[str, Any]],
) -> dict[str, Any]:
    """Вызвать инструмент и записать источник: форма записи живёт в одном месте."""
    result = await client.call_tool(tool, dict(arguments))
    sources.append({"tool": result.tool, "at": result.at, "cached": result.cached})
    return result.data


class MCPClient:
    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        ttl_by_tool: Mapping[str, float] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        budget: InstrumentsBudget | None = None,
    ) -> None:
        self._init_lock = asyncio.Lock()
        self._settings = settings
        self._transport = transport
        self._ttl_by_tool = dict(ttl_by_tool or TTL_BY_TOOL)
        self._cache = TTLCache(clock=clock)
        self._sleep = sleep
        # Без переданного бюджета клиент не считает вызовы: так живут инструменты командной строки
        # и тесты. В приложении бюджет приходит из app.state и общий с проверкой.
        self._budget = budget
        self._client: httpx.AsyncClient | None = None
        self._url: str = settings.base_url.rstrip("/")
        self._session_id: str | None = None
        self._initialized = False
        self._request_id = 0

    # START_CONTRACT: MCPClient.__aenter__
    #   PURPOSE: Открыть httpx-клиент с бандлом сертификатов и таймаутом из настроек.
    #   INPUTS: {}
    #   OUTPUTS: { MCPClient - сам клиент }
    #   SIDE_EFFECTS: [открывает сетевой клиент]
    # END_CONTRACT: MCPClient.__aenter__
    async def __aenter__(self) -> "MCPClient":
        await self.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    # START_CONTRACT: MCPClient.start
    #   PURPOSE: Создать httpx.AsyncClient; бандл сертификатов проверяется до первого вызова.
    #   INPUTS: {}
    #   OUTPUTS: { None }
    #   SIDE_EFFECTS: [открывает сетевой клиент]
    # END_CONTRACT: MCPClient.start
    async def start(self) -> None:
        if self._client is not None:
            return
        ca_bundle = self._settings.require_ca_bundle()
        self._url = self._settings.base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            verify=str(ca_bundle),
            timeout=self._settings.timeout_seconds,
            headers={
                "Authorization": f"Bearer {self._settings.token}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": PROTOCOL_VERSION,
            },
            transport=self._transport,
        )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # START_CONTRACT: MCPClient.call_tool
    #   PURPOSE: Вызвать инструмент по имени; попадание в кэш не ходит в сеть, каждый фактический вызов пишется в sources,
    #     а вызов метода сервиса инструментов списывает общий бюджет до сети.
    #   INPUTS: { name: str - имя инструмента, arguments: dict - аргументы, ttl_seconds: float | None - переопределить TTL,
    #             priority: str - "check" (по умолчанию) или "search" }
    #   OUTPUTS: { ToolResult - данные и признак кэша }
    #   SIDE_EFFECTS: [сетевой вызов MCP, запись в кэш и в журнал источников, расход бюджета]
    # END_CONTRACT: MCPClient.call_tool
    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        ttl_seconds: float | None = None,
        priority: str = CHECK,
    ) -> ToolResult:
        payload = dict(arguments or {})
        key = self._cache_key(name, payload)
        ttl = self._ttl_by_tool.get(name, DEFAULT_TTL_SECONDS) if ttl_seconds is None else ttl_seconds

        cached = self._cache.get(key, ttl)
        if cached is not None:
            record = self._record(name, cached=True)
            return ToolResult(tool=name, data=cached, cached=True, at=record["at"])

        # Кэш не ходит в брокера, поэтому и бюджет не тратит: платим только за фактический вызов.
        self._spend_budget(name, priority)
        await self.ensure_initialized()
        data = await self._request("tools/call", {"name": name, "arguments": payload}, tool=name)
        self._cache.put(key, data)
        record = self._record(name, cached=False)
        return ToolResult(tool=name, data=data, cached=False, at=record["at"])

    def _spend_budget(self, name: str, priority: str) -> None:
        """Списать вызов метода сервиса инструментов из общего бюджета до обращения к сети."""
        if self._budget is None or not name.startswith(INSTRUMENT_SERVICE_PREFIXES):
            return
        self._budget.spend(priority)

    # START_CONTRACT: MCPClient.ensure_initialized
    #   PURPOSE: Один initialize на процесс плюс notifications/initialized.
    #   INPUTS: {}
    #   OUTPUTS: { None }
    #   SIDE_EFFECTS: [сетевые вызовы при первом обращении]
    # END_CONTRACT: MCPClient.ensure_initialized
    async def ensure_initialized(self) -> None:
        if self._initialized:
            return
        # Параллельные снимки стартуют одновременно: без замка каждый делал свой initialize,
        # и холодный клиент открывал до семи сессий, гоняясь за один заголовок Mcp-Session-Id
        # (нашло ревью PR #56). Замок оставляет одну сессию на клиента.
        async with self._init_lock:
            if self._initialized:
                return
            await self.start()
        await self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pre-trade-guard", "version": __version__},
            },
            tool="initialize",
        )
        await self._notify("notifications/initialized")
        self._initialized = True

    # START_CONTRACT: MCPClient._request
    #   PURPOSE: Отправить JSON-RPC запрос, повторить только сетевые ошибки, разобрать JSON или SSE.
    #   INPUTS: { method: str - метод JSON-RPC, params: dict - параметры, tool: str - имя для сообщения об ошибке }
    #   OUTPUTS: { dict - результат JSON-RPC }
    #   SIDE_EFFECTS: [сетевой вызов, задержка между повторами]
    # END_CONTRACT: MCPClient._request
    async def _request(self, method: str, params: dict[str, Any], tool: str) -> dict[str, Any]:
        body = {"jsonrpc": "2.0", "id": self._next_id(), "method": method, "params": params}
        attempt = 0
        while True:
            try:
                response = await self._post(body, tool=tool)
                break
            except httpx.TimeoutException as error:
                raise MCPTimeout(
                    f"MCP не ответил за {self._settings.timeout_seconds:g} с при вызове {tool}"
                ) from error
            except httpx.TransportError as error:
                if attempt >= MAX_NETWORK_RETRIES:
                    raise MCPUnavailable(
                        f"MCP недоступен при вызове {tool}: {type(error).__name__}"
                    ) from error
                attempt += 1
                await self._sleep(0.05 * attempt)
            except MCPThrottled as error:
                if attempt >= MAX_THROTTLE_RETRIES:
                    raise
                attempt += 1
                await self._sleep(error.retry_after * attempt)
        return self._parse_body(response, tool=tool)

    async def _post(self, body: dict[str, Any], tool: str) -> httpx.Response:
        assert self._client is not None, "MCPClient.start() не вызван"
        # Абсолютный URL: httpx добавляет слэш к base_url и ломает путь /mcp на сервере T-Invest.
        response = await self._client.post(self._url, json=body)
        session_id = response.headers.get("mcp-session-id")
        if session_id and session_id != self._session_id:
            # T-Invest выдаёт сессию на initialize и требует её в каждом следующем запросе.
            self._session_id = session_id
            self._client.headers["Mcp-Session-Id"] = session_id
        if response.status_code >= 500:
            raise MCPUnavailable(f"MCP ответил {response.status_code} на вызов {tool}")
        if response.status_code == 429:
            retry_after = response.headers.get("retry-after")
            pause = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else THROTTLE_BACKOFF_SECONDS
            raise MCPThrottled(f"MCP ограничил частоту вызовов {tool}", retry_after=pause)
        if response.status_code >= 400:
            raise MCPError(f"MCP отклонил вызов {tool} с кодом {response.status_code}")
        return response

    async def _notify(self, method: str) -> None:
        body = {"jsonrpc": "2.0", "method": method}
        try:
            await self._post(body, tool=method)
        except httpx.TransportError:
            # Уведомление не влияет на корректность последующих вызовов.
            return

    def _parse_body(self, response: httpx.Response, tool: str) -> dict[str, Any]:
        text = response.text
        if "text/event-stream" in response.headers.get("content-type", "") or text.lstrip().startswith("data:"):
            envelope = _last_sse_payload(text)
            if envelope is None:
                raise MCPError(f"MCP вернул пустой SSE при вызове {tool}")
        else:
            try:
                envelope = json.loads(text)
            except json.JSONDecodeError as error:
                raise MCPError(f"MCP вернул не JSON при вызове {tool}") from error

        if "error" in envelope:
            message = envelope["error"].get("message", "без описания")
            raise MCPError(f"MCP вернул ошибку при вызове {tool}: {message}")

        result = envelope.get("result", {})
        if result.get("isError"):
            reason = " ".join(
                str(item.get("text", "")) for item in result.get("content") or [] if item.get("type") == "text"
            ).strip()
            kind, detail = _tool_error_kind(reason)
            raise MCPToolError(tool, kind, detail or reason[:300] or "без описания")

        content = result.get("content") or []
        for item in content:
            if item.get("type") == "text":
                text_payload = item.get("text", "")
                try:
                    parsed = json.loads(text_payload)
                except json.JSONDecodeError:
                    return {"raw": text_payload}
                return parsed if isinstance(parsed, dict) else {"data": parsed}
        if isinstance(result, dict) and result:
            return result
        raise MCPError(f"Инструмент {tool} вернул пустой результат")

    def _record(self, tool: str, cached: bool) -> dict[str, Any]:
        record = {
            "tool": tool,
            "at": utc_now_iso(),
            "cached": cached,
        }
        return record

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    @staticmethod
    def _cache_key(name: str, payload: Mapping[str, Any]) -> str:
        return name + "|" + json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)


def _last_sse_payload(text: str) -> dict[str, Any] | None:
    """Взять последнее событие data: из SSE-потока."""
    payload: dict[str, Any] | None = None
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        chunk = line[len("data:"):].strip()
        if not chunk or chunk == "[DONE]":
            continue
        try:
            parsed = json.loads(chunk)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            payload = parsed
    return payload
