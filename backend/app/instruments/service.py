# START_MODULE_CONTRACT
#   PURPOSE: Каталог инструментов T-Invest: поиск доступных бумаг, карточка и избранное клиента.
#   SCOPE: Вызовы сервиса инструментов через MCP, разбор ответов, фильтры доступности и классов,
#           кэш повторных обращений и расход бюджета сервиса инструментов.
#           HTTP-коды и схемы — в M-CHECK-API, транспорт и TTL-кэш — в M-MCP-CLIENT.
#   DEPENDS: M-MCP-CLIENT
#   LINKS: M-INSTRUMENT-CATALOG, V-M-INSTRUMENT-CATALOG, M-CHECK-API
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   ALLOWED_KINDS - разрешённые классы каталога: акции, фонды, облигации
#   INSTRUMENT_TYPE_TO_KIND - значение instrumentKind в класс каталога
#   KIND_TO_TOOL - класс каталога в инструмент карточки
#   SEARCH_TTL_SECONDS - время жизни кэша поиска и избранного в секундах
#   FAVORITES_TTL_SECONDS - время жизни кэша избранного в секундах
#   CARD_TTL_SECONDS - время жизни кэша карточки в секундах
#   MAX_SEARCH_CACHE_ENTRIES - предел числа записей кэша поиска
#   MAX_CARD_CACHE_ENTRIES - предел числа записей кэша карточек
#   MAX_KIND_CACHE_ENTRIES - предел числа записей памяти о классах инструментов
#   SEARCH_VIEW - набор полей ответа поиска: идентификаторы, статика и флаги торговли
#   CARD_VIEW - набор полей ответа карточки: идентификаторы, статика, флаги торговли, рыночные данные
#   CARD_TOOLS - порядок инструментов карточки, когда класс инструмента ещё неизвестен
#   Caller - протокол вызывающего MCP: вызов инструмента по имени
#   InstrumentSummary - краткая строка каталога: тикер, имя, класс, тип и метки
#   InstrumentCard - карточка инструмента: лот, шаг цены, валюта и торговый статус
#   InstrumentNotFound - инструмент не найден ни в одном разрешённом классе
#   InstrumentNotTradable - инструмент найден, но торговля через API недоступна
#   InstrumentCatalog - поиск, избранное и карточка поверх вызовов сервиса инструментов
#   InstrumentCatalog.search - найти доступные бумаги по свободному запросу
#   InstrumentCatalog.favorites - избранное клиента с теми же фильтрами
#   InstrumentCatalog.card - карточка инструмента по uid
# END_MODULE_MAP
"""Каталог инструментов: поиск бумаги и её карточка.

Поиск отдаёт `InstrumentShort` — без лотности и шага цены, поэтому выбор бумаги состоит из двух
обращений: поиск даёт имя и признаки доступности, карточка (`invest_get_share` / `invest_get_bond` /
`invest_get_etf`) — лотность, шаг цены и валюту. Лотность в выдаче поиска появляется только тогда,
когда карточка уже лежит в кэше: поиск не имеет права тратить запросы сервиса инструментов на
пачки карточек, потому что тот же лимит расходует проверка заявки (см. `app.mcp.budget`).

Разбор ответов намеренно терпим к пропускам: отсутствие поля не роняет разбор, а незнакомый класс
инструмента отбрасывается — в каталоге остаются только акции, фонды и облигации.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

from app.mcp.budget import CHECK, SEARCH
from app.mcp.client import MCPError, MCPTimeout, MCPUnavailable, ToolResult

ALLOWED_KINDS: tuple[str, ...] = ("share", "etf", "bond")
INSTRUMENT_TYPE_TO_KIND: dict[str, str] = {
    "INSTRUMENT_TYPE_SHARE": "share",
    "INSTRUMENT_TYPE_ETF": "etf",
    "INSTRUMENT_TYPE_BOND": "bond",
}
KIND_TO_TOOL: dict[str, str] = {
    "share": "invest_get_share",
    "etf": "invest_get_etf",
    "bond": "invest_get_bond",
}

SEARCH_TTL_SECONDS = 600.0
FAVORITES_TTL_SECONDS = 300.0
CARD_TTL_SECONDS = 3600.0

# Ключи кэшей — сырые строка запроса и uid инструмента, поэтому у каждого кэша есть предел
# записей: истёкшие удаляются при обращении, самые старые вытесняются первыми.
MAX_SEARCH_CACHE_ENTRIES = 128
MAX_CARD_CACHE_ENTRIES = 256
MAX_KIND_CACHE_ENTRIES = 512

# Без responseView MCP отдаёт только имя и uid: он режет ответ до BASE.
SEARCH_VIEW = ["BASE", "IDENTIFIERS", "STATIC_DATA", "TRADING_FLAGS"]
# MARKET_DATA обязателен: без него брокер не отдаёт minPriceIncrement, и шаг цены
# приходит пустым (проверено живым вызовом, docs/evidence/C-024.md).
CARD_VIEW = ["IDENTIFIERS", "STATIC_DATA", "TRADING_FLAGS", "MARKET_DATA"]
# Класс инструмента неизвестен: пробуем инструменты карточки по очереди, пока один не ответит.
CARD_TOOLS: tuple[str, ...] = ("invest_get_share", "invest_get_etf", "invest_get_bond")


# START_CONTRACT: Caller
#   PURPOSE: Описать минимум клиента MCP, который нужен каталогу: вызов инструмента по имени.
#   INPUTS: { name: str - имя инструмента, arguments: Mapping | None - аргументы,
#             ttl_seconds: float | None - время жизни кэша ответа, priority: str - доля бюджета }
#   OUTPUTS: { ToolResult - данные ответа и признак кэша }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: Caller
class Caller(Protocol):
    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        ttl_seconds: float | None = None,
        priority: str = CHECK,
    ) -> ToolResult: ...


@dataclass(frozen=True)
class InstrumentSummary:
    """Строка каталога: то, что видно в списке выбора бумаги."""

    ticker: str
    class_code: str
    instrument_uid: str
    name: str
    kind: str
    lot_size: int | None
    currency: str | None
    for_qual_investor: bool
    weekend: bool


@dataclass(frozen=True)
class InstrumentCard:
    """Карточка инструмента: лот, шаг цены, валюта и торговый статус."""

    ticker: str
    class_code: str
    instrument_uid: str
    name: str
    kind: str
    lot_size: int
    tick_size: str | None
    currency: str
    trading_status: str | None
    api_trade_available: bool
    for_qual_investor: bool
    weekend: bool


class InstrumentNotFound(LookupError):
    """Инструмент не найден в каталоге: ни один разрешённый класс его не знает."""


class InstrumentNotTradable(RuntimeError):
    """Инструмент найден, но торги через API по нему недоступны."""


# START_CONTRACT: _now
#   PURPOSE: Одно монотонное время для всех кэшей каталога: тесты двигают его и проверяют истечение.
#   INPUTS: {}
#   OUTPUTS: { float - монотонные секунды }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _now
# Порядок классов в выдаче: брокер отдаёт всё подряд, и по запросу "SBER" облигации
# оказывались выше акции. Акции и фонды — то, с чем работает проверка заявки, поэтому
# они идут первыми, облигации — после. Сортировка устойчивая: внутри класса порядок
# брокера сохраняется.
_KIND_PRIORITY = {"share": 0, "etf": 1, "bond": 2}


def _by_kind(items: list[InstrumentSummary]) -> list[InstrumentSummary]:
    return sorted(items, key=lambda item: _KIND_PRIORITY.get(item.kind, len(_KIND_PRIORITY)))


def _now() -> float:
    return time.monotonic()


# START_CONTRACT: _pick
#   PURPOSE: Достать первое непустое поле ответа: MCP отдаёт camelCase, но запасные имена не мешают.
#   INPUTS: { payload: Mapping - ответ инструмента, names: str - имена поля по порядку }
#   OUTPUTS: { Any - значение или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _pick
def _pick(payload: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        value = payload.get(name)
        if value is not None:
            return value
    return None


def _as_bool(value: Any, default: bool = False) -> bool:
    """Привести флаг к bool: строка «true» из JSON тоже считается истиной."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y", "да"}
    return bool(value)


def _ticker(payload: Mapping[str, Any]) -> str:
    return str(_pick(payload, "ticker") or "")


def _class_code(payload: Mapping[str, Any]) -> str:
    return str(_pick(payload, "classCode", "class_code") or "")


def _uid(payload: Mapping[str, Any]) -> str:
    return str(
        _pick(
            payload,
            "instrumentUid",
            "instrument_uid",
            "uid",
            "positionUid",
            "figi",
        )
        or ""
    )


def _name(payload: Mapping[str, Any]) -> str:
    return str(_pick(payload, "name", "displayName", "shortName") or "")


def _kind(payload: Mapping[str, Any]) -> str | None:
    """Класс каталога: None — поля нет, пустая строка — класс назван, но нам не подходит."""
    raw = _pick(payload, "instrumentKind", "instrument_kind", "instrumentType", "instrument_type")
    if raw is None:
        return None
    text = str(raw).strip()
    if text in INSTRUMENT_TYPE_TO_KIND:
        return INSTRUMENT_TYPE_TO_KIND[text]
    lowered = text.lower()
    return lowered if lowered in ALLOWED_KINDS else ""


def _blocked(payload: Mapping[str, Any]) -> bool:
    return _as_bool(_pick(payload, "blockedTcaFlag", "blocked_tca_flag"))


def _api_trade_available(payload: Mapping[str, Any]) -> bool:
    """Признак «торгуется через API»; пропуск поля не прячет бумагу (как в M-MARKET-SNAPSHOT)."""
    return _as_bool(
        _pick(payload, "apiTradeAvailableFlag", "api_trade_available_flag", "apiTradeAvailable"),
        default=True,
    )


def _for_qual_investor(payload: Mapping[str, Any]) -> bool:
    return _as_bool(_pick(payload, "forQualInvestorFlag", "for_qual_investor_flag"))


def _weekend(payload: Mapping[str, Any]) -> bool:
    return _as_bool(_pick(payload, "weekendFlag", "weekend_flag"))


def _currency_text(value: Any) -> str | None:
    text = str(value).strip().lower() if value is not None else ""
    return text or None


def _instruments(payload: Any) -> list[Mapping[str, Any]]:
    """Достать список инструментов: MCP кладёт его под разные ключи, а список может быть и голым."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, Mapping)]
    if not isinstance(payload, Mapping):
        return []
    for key in (
        "instruments",
        "favoriteInstruments",
        "favorite_instruments",
        "favorites",
        "data",
        "items",
    ):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, Mapping)]
    single = payload.get("instrument")
    return [single] if isinstance(single, Mapping) else []


# START_CONTRACT: _trading_status
#   PURPOSE: Достать код торгового статуса из ответа invest_get_trading_statuses.
#   INPUTS: { payload: Any - ответ инструмента или его список статусов }
#   OUTPUTS: { str | None - код статуса или None, если поля нет }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _trading_status
def _trading_status(payload: Any) -> str | None:
    if not isinstance(payload, Mapping):
        return None
    statuses = payload.get("tradingStatuses")
    if isinstance(statuses, list) and statuses and isinstance(statuses[0], Mapping):
        payload = statuses[0]
    elif isinstance(statuses, Mapping):
        payload = statuses
    raw = _pick(payload, "tradingStatus", "trading_status", "status")
    return str(raw) if raw else None


# START_CONTRACT: _tick_size
#   PURPOSE: Оставить шаг цены строкой, как его отдал MCP: без пересчёта в Decimal.
#   INPUTS: { payload: Mapping - карточка инструмента }
#   OUTPUTS: { str | None - шаг цены строкой или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: _tick_size
def _tick_size(payload: Mapping[str, Any]) -> str | None:
    raw = _pick(payload, "minPriceIncrement", "min_price_increment", "tickSize", "tick_size")
    if raw is None:
        return None
    if isinstance(raw, Mapping):
        if "value" in raw:
            return str(raw["value"])
        # Quotation: units и nano склеиваются строками, арифметика здесь не нужна.
        units = str(raw.get("units") or "0").strip() or "0"
        nano = str(raw.get("nano") or "0").strip() or "0"
        fraction = nano.rjust(9, "0").rstrip("0") if nano.isdigit() else ""
        return f"{units}.{fraction}" if fraction else units
    return str(raw)


def _wanted_kinds(kinds: Sequence[str]) -> tuple[str, ...]:
    """Оставить только разрешённые классы: опционы, фьючерсы и валюты в C-024 не входят."""
    wanted: list[str] = []
    for kind in kinds:
        text = str(kind).strip().lower()
        if text in ALLOWED_KINDS and text not in wanted:
            wanted.append(text)
    return tuple(wanted)


# START_CONTRACT: InstrumentCatalog
#   PURPOSE: Дать HTTP-слою поиск, избранное и карточку, не выпуская наружу форму ответов MCP.
#   INPUTS: { call: Caller - вызывающий MCP (бюджет сервиса живёт в клиенте: он один списывает) }
#   OUTPUTS: { InstrumentCatalog - каталог }
#   SIDE_EFFECTS: [держит кэш поиска, избранного и карточек в памяти процесса]
# END_CONTRACT: InstrumentCatalog
class InstrumentCatalog:
    def __init__(self, call: Caller) -> None:
        self._call = call
        # Счётчик — не наш: каталог только помечает вызовы приоритетом SEARCH, а списывает их
        # MCPClient. Параметр обязателен, чтобы рядом молча не завёлся второй владелец бюджета.
        self._searches: dict[str, tuple[float, list[InstrumentSummary]]] = {}
        self._favorites: tuple[float, list[InstrumentSummary]] | None = None
        self._cards: dict[str, tuple[float, InstrumentCard]] = {}
        # Класс, уже известный по поиску или карточке: он выбирает инструмент карточки без промахов.
        self._kinds: dict[str, tuple[float, str]] = {}

    # START_CONTRACT: InstrumentCatalog.search
    #   PURPOSE: Найти доступные бумаги одним вызовом поиска: фильтры классов, доступности и лотность
    #     из уже полученной карточки.
    #   INPUTS: { query: str - свободный запрос, kinds: Sequence[str] - классы,
    #             limit: int - предел выдачи }
    #   OUTPUTS: { list[InstrumentSummary] - найденные бумаги }
    #   SIDE_EFFECTS: [вызов MCP, расход бюджета, запись в кэш]
    # END_CONTRACT: InstrumentCatalog.search
    async def search(
        self,
        query: str,
        kinds: Sequence[str] = ALLOWED_KINDS,
        limit: int = 20,
    ) -> list[InstrumentSummary]:
        text = (query or "").strip()
        wanted = _wanted_kinds(kinds)
        if not text or not wanted or limit <= 0:
            return []
        key = f"{text}|{','.join(wanted)}"
        cached = self._cache_get(self._searches, key, SEARCH_TTL_SECONDS)
        if cached is not None:
            return cached[:limit]

        # Один вызов без instrumentKind: брокер не сужает выдачу по классу, а лишние вызовы тратят
        # общий бюджет поиска. Классы фильтруются ниже, по полю instrumentKind ответа.
        payload = await self._request(
            "invest_find_instrument",
            {
                "query": text,
                "apiTradeAvailableFlag": True,
                "responseView": SEARCH_VIEW,
            },
            SEARCH_TTL_SECONDS,
        )

        found: list[InstrumentSummary] = []
        seen: set[str] = set()
        for raw in _instruments(payload):
            summary = self._summary(raw)
            if summary is None or summary.kind not in wanted or summary.instrument_uid in seen:
                continue
            seen.add(summary.instrument_uid)
            found.append(summary)
        found = _by_kind(found)
        self._cache_put(self._searches, key, found, SEARCH_TTL_SECONDS, MAX_SEARCH_CACHE_ENTRIES)
        return found[:limit]

    # START_CONTRACT: InstrumentCatalog.favorites
    #   PURPOSE: Отдать избранное клиента теми же фильтрами и ограничением по классам.
    #   INPUTS: { limit: int - предел выдачи }
    #   OUTPUTS: { list[InstrumentSummary] - избранные бумаги }
    #   SIDE_EFFECTS: [вызов MCP, расход бюджета, запись в кэш]
    # END_CONTRACT: InstrumentCatalog.favorites
    async def favorites(self, limit: int = 20) -> list[InstrumentSummary]:
        if limit <= 0:
            return []
        if self._favorites is not None:
            stored_at, items = self._favorites
            if _now() - stored_at < FAVORITES_TTL_SECONDS:
                return items[:limit]
        payload = await self._request("invest_get_favorite_instruments", {}, FAVORITES_TTL_SECONDS)
        found: list[InstrumentSummary] = []
        seen: set[str] = set()
        for raw in _instruments(payload):
            # Явно запрещённые и не торгуемые через API бумаги не обогащаем поиском:
            # это лишние вызовы бюджета, а показать их всё равно нельзя.
            if _blocked(raw) or not _api_trade_available(raw):
                continue
            named_kind = _kind(raw)
            if named_kind and named_kind not in ALLOWED_KINDS:
                continue
            summary = self._summary(raw)
            if summary is None:
                # Брокер отдаёт избранное без uid и без признака API-торговли: такие строки
                # добираются поиском по тикеру, иначе избранное приходило пустым в живом
                # режиме, хотя в песочнице бумаги есть (нашёл e2e-прогон 30.11).
                summary = await self._resolve_favorite(raw)
            if summary is None or summary.instrument_uid in seen:
                continue
            seen.add(summary.instrument_uid)
            found.append(summary)
        found = _by_kind(found)
        self._favorites = (_now(), found)
        return found[:limit]

    # START_CONTRACT: InstrumentCatalog.card
    #   PURPOSE: Отдать карточку инструмента по uid, выбрав инструмент по известному классу,
    #     а при неизвестном классе — перебором разрешённых; ненайденное и неторгуемое различаются.
    #   INPUTS: { uid: str - идентификатор инструмента }
    #   OUTPUTS: { InstrumentCard - карточка }
    #   SIDE_EFFECTS: [вызовы MCP, расход бюджета, запись в кэш]
    # END_CONTRACT: InstrumentCatalog.card
    async def card(self, uid: str) -> InstrumentCard:
        key = (uid or "").strip()
        if not key:
            raise InstrumentNotFound("Инструмент не найден: пустой идентификатор.")
        cached = self._cache_get(self._cards, key, CARD_TTL_SECONDS)
        if cached is not None:
            return cached

        for tool in self._card_order(key):
            try:
                payload = await self._request(
                    tool,
                    {
                        "instrumentId": key,
                        "idType": "INSTRUMENT_ID_TYPE_UID",
                        "responseView": CARD_VIEW,
                    },
                    CARD_TTL_SECONDS,
                )
            except (MCPUnavailable, MCPTimeout):
                # Недоступность транспорта не выдаём за «инструмента нет».
                raise
            except MCPError:
                # Отказ инструмента на чужом классе — повод попробовать следующий.
                continue
            card = await self._card_from_payload(payload, key, tool)
            if card is None:
                continue
            self._cache_put(self._cards, key, card, CARD_TTL_SECONDS, MAX_CARD_CACHE_ENTRIES)
            self._cache_put(self._kinds, key, card.kind, CARD_TTL_SECONDS, MAX_KIND_CACHE_ENTRIES)
            return card
        raise InstrumentNotFound(f"Инструмент {key} не найден в каталоге T-Invest.")

    # START_CONTRACT: InstrumentCatalog._card_from_payload
    #   PURPOSE: Собрать карточку из ответа инструмента и отказать, если торговля через API закрыта.
    #   INPUTS: { payload: Any - ответ invest_get_share/bond/etf, uid: str - идентификатор,
    #             tool: str - имя ответившего инструмента }
    #   OUTPUTS: { InstrumentCard | None - карточка или None, если ответ пуст }
    #   SIDE_EFFECTS: [вызов invest_get_trading_statuses, если статуса нет в карточке]
    # END_CONTRACT: InstrumentCatalog._card_from_payload
    async def _card_from_payload(self, payload: Any, uid: str, tool: str) -> InstrumentCard | None:
        raw: Any = payload
        if isinstance(raw, Mapping) and isinstance(raw.get("instrument"), Mapping):
            raw = raw["instrument"]
        if not isinstance(raw, Mapping):
            return None
        payload_uid = str(_pick(raw, "instrumentUid", "instrument_uid", "uid") or "")
        if payload_uid and payload_uid != uid:
            # Ответ не про запрошенный инструмент: значит, инструмент карточки выбран неверно.
            return None
        ticker = _ticker(raw)
        name = _name(raw)
        if not ticker and not name:
            return None
        kind = _kind(raw) or _kind_of_tool(tool)
        api_available = _api_trade_available(raw)
        if not api_available or _blocked(raw):
            reason = "инструмент не торгуется через API" if not api_available else "инструмент заблокирован"
            raise InstrumentNotTradable(f"{ticker or uid}: {reason}.")
        status = _trading_status(raw)
        if status is None:
            status = await self._trading_status(uid)
        return InstrumentCard(
            ticker=ticker,
            class_code=_class_code(raw),
            instrument_uid=str(_pick(raw, "instrumentUid", "instrument_uid", "uid") or uid),
            name=name or ticker or uid,
            kind=kind,
            lot_size=int(_pick(raw, "lot", "lotSize", "lot_size") or 1),
            tick_size=_tick_size(raw),
            currency=_currency_text(_pick(raw, "currency", "priceCurrency", "price_currency")) or "rub",
            trading_status=status,
            api_trade_available=api_available,
            for_qual_investor=_for_qual_investor(raw),
            weekend=_weekend(raw),
        )

    # START_CONTRACT: InstrumentCatalog._trading_status
    #   PURPOSE: Узнать торговый статус отдельным вызовом; сбой статуса не отменяет карточку.
    #   INPUTS: { uid: str - идентификатор инструмента }
    #   OUTPUTS: { str | None - код статуса или None }
    #   SIDE_EFFECTS: [вызов MCP, расход бюджета]
    # END_CONTRACT: InstrumentCatalog._trading_status
    async def _trading_status(self, uid: str) -> str | None:
        try:
            # TTL не переопределяем: торговый статус живёт секунды, у клиента для него свой TTL.
            payload = await self._request(
                "invest_get_trading_statuses", {"instrumentId": [uid]}, None
            )
        except MCPError:
            # Статус — дополнение к карточке: его отсутствие деградация, а не отказ.
            return None
        return _trading_status(payload)

    # START_CONTRACT: InstrumentCatalog._request
    #   PURPOSE: Вызвать сервис инструментов с приоритетом поиска: списание бюджета делает клиент.
    #   INPUTS: { name: str - имя инструмента, arguments: Mapping - аргументы, ttl_seconds: float - TTL }
    #   OUTPUTS: { dict - разобранный ответ }
    #   SIDE_EFFECTS: [сетевой вызов MCP, расход бюджета в клиенте, запись в TTL-кэш клиента]
    # END_CONTRACT: InstrumentCatalog._request
    async def _request(
        self, name: str, arguments: Mapping[str, Any], ttl_seconds: float | None
    ) -> dict[str, Any]:
        result = await self._call.call_tool(
            name, dict(arguments), ttl_seconds=ttl_seconds, priority=SEARCH
        )
        return result.data if isinstance(result.data, dict) else {"data": result.data}

    # START_CONTRACT: InstrumentCatalog._summary
    #   PURPOSE: Собрать строку каталога и отбросить недоступное, заблокированное и чужие классы.
    #   INPUTS: { raw: Mapping - инструмент из ответа MCP }
    #   OUTPUTS: { InstrumentSummary | None - строка или None, если бумага не подходит }
    #   SIDE_EFFECTS: [запоминает класс инструмента для выбора инструмента карточки]
    # END_CONTRACT: InstrumentCatalog._summary
    def _summary(self, raw: Mapping[str, Any]) -> InstrumentSummary | None:
        if _blocked(raw) or not _api_trade_available(raw):
            return None
        kind = _kind(raw)
        if kind not in ALLOWED_KINDS:
            # Класс не назван или назван вне C-024: опционы, фьючерсы и валюты каталог не отдаёт.
            return None
        uid = _uid(raw)
        if not uid:
            return None
        card = self._cached_card(uid)
        ticker = _ticker(raw)
        currency = _currency_text(_pick(raw, "currency", "priceCurrency", "price_currency"))
        self._cache_put(self._kinds, uid, kind, CARD_TTL_SECONDS, MAX_KIND_CACHE_ENTRIES)
        return InstrumentSummary(
            ticker=ticker,
            class_code=_class_code(raw),
            instrument_uid=uid,
            name=_name(raw) or (card.name if card is not None else "") or ticker,
            kind=kind,
            # Лотность и валюта берутся только из уже полученной карточки: за ней поиск не ходит.
            lot_size=card.lot_size if card is not None else None,
            currency=currency or (card.currency if card is not None else None),
            for_qual_investor=_for_qual_investor(raw),
            weekend=_weekend(raw),
        )

    async def _resolve_favorite(self, raw: Mapping[str, Any]) -> InstrumentSummary | None:
        """Достроить избранную бумагу поиском по тикеру и режиму торгов.

        Ответ `invest_get_favorite_instruments` содержит только тикер, режим, имя и класс —
        без uid и признака доступности, поэтому каталог не мог отдать избранное в живом режиме.
        Поиск по тикеру даёт полную строку; если совпадения нет, бумага просто не показывается.
        """
        ticker = _ticker(raw)
        if not ticker:
            return None
        class_code = _class_code(raw).upper()
        kind = _kind(raw)
        try:
            candidates = await self.search(ticker, ALLOWED_KINDS, limit=20)
        except Exception:  # noqa: BLE001 - избранное не должно ломать экран
            return None
        for candidate in candidates:
            if class_code and candidate.class_code.upper() != class_code:
                continue
            if kind in ALLOWED_KINDS and candidate.kind != kind:
                continue
            return candidate
        return None

    def _card_order(self, uid: str) -> tuple[str, ...]:
        """Инструмент карточки по известному классу первым, остальные — запасные."""
        known_kind = self._cache_get(self._kinds, uid, CARD_TTL_SECONDS)
        known = KIND_TO_TOOL.get(known_kind or "")
        if known is None:
            return CARD_TOOLS
        return (known,) + tuple(tool for tool in CARD_TOOLS if tool != known)

    def _cached_card(self, uid: str) -> InstrumentCard | None:
        return self._cache_get(self._cards, uid, CARD_TTL_SECONDS)

    @staticmethod
    def _cache_get(
        store: dict[str, tuple[float, Any]], key: str, ttl_seconds: float
    ) -> Any | None:
        entry = store.get(key)
        if entry is None:
            return None
        stored_at, value = entry
        if _now() - stored_at >= ttl_seconds:
            # Истёкшую запись не держим: иначе кэш растёт вместе с числом уникальных ключей.
            store.pop(key, None)
            return None
        return value

    @staticmethod
    def _cache_put(
        store: dict[str, tuple[float, Any]],
        key: str,
        value: Any,
        ttl_seconds: float,
        limit: int,
    ) -> None:
        """Записать значение, вычистив истёкшее и вытеснив самую старую запись при пределе."""
        now = _now()
        for expired in [item for item, (stored_at, _) in store.items() if now - stored_at >= ttl_seconds]:
            store.pop(expired, None)
        if key not in store and len(store) >= limit:
            oldest = min(store, key=lambda item: store[item][0])
            store.pop(oldest, None)
        store[key] = (now, value)


def _kind_of_tool(tool: str) -> str:
    """Класс каталога по имени инструмента карточки, когда сам ответ класса не назвал."""
    for kind, name in KIND_TO_TOOL.items():
        if name == tool:
            return kind
    return "share"
