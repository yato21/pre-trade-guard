"""T-002: каталог инструментов — поиск, карточка, избранное, кэш и бюджет сервиса инструментов.

Фикстуры в `tests/fixtures/instruments/` — записанные ответы MCP в форме, которую отдаёт
`tools/call` (camelCase и Quotation), а не ответы наших ручек: тесты проверяют разбор именно их.
Фиктивный вызывающий считает вызовы, поэтому кэш проверяется счётчиком, а не временем.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import pytest

from app.instruments.service import (
    ALLOWED_KINDS,
    MAX_CARD_CACHE_ENTRIES,
    MAX_SEARCH_CACHE_ENTRIES,
    SEARCH_TTL_SECONDS,
    InstrumentCatalog,
    InstrumentNotFound,
    InstrumentNotTradable,
)
from app.mcp.budget import CHECK, SEARCH, InstrumentsBudget, InstrumentsBudgetExhausted
from app.mcp.client import (
    INSTRUMENT_SERVICE_PREFIXES,
    MCPError,
    MCPUnavailable,
    ToolResult,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "instruments"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeCaller:
    """Фиктивный MCP: отдаёт записанные ответы, считает вызовы и, как клиент, тратит бюджет.

    Списание повторяет `MCPClient`: только методы сервиса инструментов и только до вызова
    обработчика, поэтому отказ по бюджету виден тесту как отсутствие вызова.
    """

    def __init__(
        self,
        handlers: Mapping[str, Any] | None = None,
        errors: Mapping[str, Exception] | None = None,
        budget: InstrumentsBudget | None = None,
    ) -> None:
        self.handlers = dict(handlers or {})
        self.errors = dict(errors or {})
        self.budget = budget
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.priorities: list[tuple[str, str]] = []

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        ttl_seconds: float | None = None,
        priority: str = CHECK,
    ) -> ToolResult:
        payload = dict(arguments or {})
        self.priorities.append((name, priority))
        if self.budget is not None and name.startswith(INSTRUMENT_SERVICE_PREFIXES):
            self.budget.spend(priority)
        self.calls.append((name, payload))
        if name in self.errors:
            raise self.errors[name]
        handler = self.handlers.get(name, {})
        data = handler(payload) if callable(handler) else handler
        return ToolResult(tool=name, data=data, cached=False, at="2026-11-30T00:00:00+00:00")

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def arguments_for(self, name: str) -> list[dict[str, Any]]:
        return [arguments for tool, arguments in self.calls if tool == name]


def find_handler(arguments: Mapping[str, Any]) -> Any:
    """Ответ поиска: один вызов без instrumentKind отдаёт инструменты всех разрешённых классов."""
    del arguments
    return {
        "instruments": (
            fixture("find-share.json")["instruments"]
            + fixture("find-etf.json")["instruments"]
            + fixture("find-bond.json")["data"]
        )
    }


def catalog_handlers() -> dict[str, Any]:
    return {
        "invest_find_instrument": find_handler,
        "invest_get_favorite_instruments": fixture("favorites.json"),
        "invest_get_share": fixture("card-share.json"),
        "invest_get_bond": fixture("card-bond.json"),
        "invest_get_etf": {},
        "invest_get_trading_statuses": fixture("trading-statuses.json"),
    }


def catalog(caller: FakeCaller, budget: InstrumentsBudget | None = None) -> InstrumentCatalog:
    shared = budget if budget is not None else InstrumentsBudget()
    caller.budget = shared
    return InstrumentCatalog(call=caller)


async def test_search_applies_availability_filters() -> None:
    """Поиск выбрасывает заблокированное и неторгуемое, а чужие классы не пропускает."""
    caller = FakeCaller(catalog_handlers())
    found = await catalog(caller).search("SBER")

    assert [item.ticker for item in found] == ["SBER", "QUAL", "NFL", "TMOS", "SU26238RMFS4"]
    assert [item.kind for item in found] == ["share", "share", "share", "etf", "bond"]
    sber = found[0]
    assert (sber.class_code, sber.instrument_uid) == ("TQBR", "uid-sber")
    assert sber.name == "Сбербанк"
    # Лотности и валюты в InstrumentShort нет: поиск их не выдумывает.
    assert sber.lot_size is None
    assert sber.currency is None
    assert (sber.for_qual_investor, sber.weekend) == (False, False)
    assert (found[1].for_qual_investor, found[1].weekend) == (True, True)
    # Пропуск флагов доступности не роняет разбор и не прячет бумагу.
    assert found[2].instrument_uid == "uid-nofields"
    assert "invest_get_share" not in caller.names(), "поиск не ходит за карточками"


async def test_search_makes_one_call_and_filters_kinds_in_code() -> None:
    """Поиск — одна выгрузка без instrumentKind; запрошенные и запрещённые классы сужаются в коде."""
    caller = FakeCaller(catalog_handlers())
    found = await catalog(caller).search("SBER")

    assert caller.names() == ["invest_find_instrument"], "поиск не должен ходить в MCP по классам"
    arguments = caller.arguments_for("invest_find_instrument")[0]
    assert "instrumentKind" not in arguments, "класс фильтруется по ответу, а не аргументом"
    assert [item.ticker for item in found] == ["SBER", "QUAL", "NFL", "TMOS", "SU26238RMFS4"]

    caller = FakeCaller(catalog_handlers())
    only_etf = await catalog(caller).search("SBER", kinds=("etf",))

    assert [item.ticker for item in only_etf] == ["TMOS"]
    assert only_etf[0].kind == "etf"
    assert len(caller.arguments_for("invest_find_instrument")) == 1, "фильтр не добавляет вызовов"

    caller = FakeCaller(catalog_handlers())
    forbidden = await catalog(caller).search("SBER", kinds=("futures", "option", "currency"))

    assert forbidden == [], "опционы, фьючерсы и валюты не возвращаются, даже если их попросили"
    assert caller.calls == [], "запрещённые классы не доходят до MCP"


async def test_search_and_card_spend_the_search_share() -> None:
    """Каталожный слой помечает свои вызовы приоритетом SEARCH: бюджет списывает клиент."""
    caller = FakeCaller(catalog_handlers())
    service = catalog(caller)

    await service.search("SBER")
    await service.card("uid-sber")

    assert caller.priorities, "вызовы должны доходить до клиента"
    assert {priority for _, priority in caller.priorities} == {SEARCH}


async def test_search_asks_for_api_trade_available_and_full_fields() -> None:
    """Поиск просит только торгуемое через API и те поля, без которых нет фильтров и классов."""
    caller = FakeCaller(catalog_handlers())
    await catalog(caller).search("SBER")

    arguments = caller.arguments_for("invest_find_instrument")[0]
    assert arguments["apiTradeAvailableFlag"] is True
    assert arguments["query"] == "SBER"
    assert set(arguments["responseView"]) >= {"IDENTIFIERS", "STATIC_DATA", "TRADING_FLAGS"}


async def test_search_takes_lot_from_cached_card_only() -> None:
    """Лотность в поиске появляется из уже полученной карточки и не стоит отдельного запроса."""
    caller = FakeCaller(catalog_handlers())
    service = catalog(caller)
    card = await service.card("uid-sber")
    calls_before = len(caller.calls)

    found = await service.search("SBER")

    assert card.lot_size == 10
    assert found[0].lot_size == 10
    assert found[0].currency == "rub"
    after_search = caller.calls[calls_before:]
    assert {name for name, _ in after_search} == {"invest_find_instrument"}


async def test_repeated_search_does_not_call_mcp_twice() -> None:
    """Одинаковый поиск второй раз берётся из кэша: счётчик вызовов не растёт."""
    caller = FakeCaller(catalog_handlers())
    service = catalog(caller)
    first = await service.search("SBER")
    calls_after_first = len(caller.calls)

    second = await service.search("SBER")

    assert second == first
    assert len(caller.calls) == calls_after_first, "кэш поиска не должен ходить в MCP"


async def test_search_accepts_bare_list_response() -> None:
    """Голый список в ответе (клиент оборачивает массив в data) разбирается так же."""
    caller = FakeCaller(
        {"invest_find_instrument": lambda arguments: fixture("find-bond.json")["data"]}
    )

    found = await catalog(caller).search("ОФЗ", kinds=("bond",))

    assert [item.ticker for item in found] == ["SU26238RMFS4"]


async def test_favorites_applies_same_filters_and_figi_fallback() -> None:
    """Избранное фильтруется теми же правилами; идентификатор берётся из figi, если uid нет."""
    caller = FakeCaller(catalog_handlers())
    found = await catalog(caller).favorites()

    assert [item.ticker for item in found] == ["SBER", "GAZP"]
    gazp = found[1]
    assert gazp.instrument_uid == "BBG004730N88"
    assert gazp.kind == "share"
    assert gazp.name == "GAZP", "имени в избранном нет — показываем тикер, а не пустоту"
    # Избранное только читаем: недостающие uid добираются поиском по тикеру (живой ответ
    # брокера не содержит uid и признака API-торговли), но никаких правок избранного нет.
    names = [name for name, _ in caller.calls]
    assert names[0] == "invest_get_favorite_instruments"
    assert set(names[1:]) <= {"invest_find_instrument"}, "обогащение — только чтение"
    assert not any("edit" in name or "create" in name for name in names), "наш код избранное не меняет"


async def test_favorites_uses_cached_card_for_name_and_lot() -> None:
    """Карточка в кэше дополняет избранное лотностью, валютой и именем без новых запросов."""
    caller = FakeCaller(catalog_handlers())
    service = catalog(caller)
    calls_before = len(caller.calls)

    await service.card("uid-sber")
    favorite = (await service.favorites())[0]

    assert (favorite.lot_size, favorite.currency, favorite.name) == (10, "rub", "Сбербанк")
    assert "invest_get_share" not in caller.names()[calls_before + 1 :]


async def test_card_returns_lot_tick_currency_and_status() -> None:
    """Карточка отдаёт лотность, шаг цены строкой, валюту и торговый статус."""
    caller = FakeCaller(catalog_handlers())
    card = await catalog(caller).card("uid-sber")

    assert (card.ticker, card.class_code, card.kind) == ("SBER", "TQBR", "share")
    assert card.lot_size == 10
    assert card.tick_size == "0.01"
    assert card.currency == "rub"
    assert card.trading_status == "SECURITY_TRADING_STATUS_NORMAL_TRADING"
    assert card.api_trade_available is True
    arguments = caller.arguments_for("invest_get_trading_statuses")[0]
    assert arguments["instrumentId"] == ["uid-sber"]


async def test_card_uses_known_kind_without_guessing() -> None:
    """Класс, известный из поиска, выбирает инструмент карточки без промахов по чужому классу."""
    caller = FakeCaller(catalog_handlers())
    service = catalog(caller)
    await service.search("ОФЗ", kinds=("bond",))
    calls_before = len(caller.calls)

    card = await service.card("uid-ofz")

    assert card.tick_size == "0.001"
    assert card.lot_size == 1
    assert caller.names()[calls_before] == "invest_get_bond"


async def test_card_unknown_uid_is_not_found() -> None:
    """Отказ всех инструментов карточки по одному uid — доменная ошибка «не найден»."""
    error = MCPError("Инструмент не найден")
    caller = FakeCaller(errors={"invest_get_share": error, "invest_get_etf": error, "invest_get_bond": error})

    with pytest.raises(InstrumentNotFound):
        await catalog(caller).card("uid-missing")


async def test_card_transport_failure_is_not_not_found() -> None:
    """Недоступность MCP не выдаётся за «инструмента нет»."""
    caller = FakeCaller(errors={"invest_get_share": MCPUnavailable("MCP недоступен")})

    with pytest.raises(MCPUnavailable):
        await catalog(caller).card("uid-sber")


async def test_card_not_tradable_is_separate_error() -> None:
    """Найденный, но неторгуемый через API инструмент — отдельная ошибка с причиной."""
    caller = FakeCaller({"invest_get_share": fixture("card-not-tradable.json")})

    with pytest.raises(InstrumentNotTradable) as failure:
        await catalog(caller).card("uid-off")

    assert "не торгуется через API" in str(failure.value)


async def test_card_is_cached() -> None:
    """Повторная карточка не тратит запросы: счётчик вызовов не растёт."""
    caller = FakeCaller(catalog_handlers())
    service = catalog(caller)
    first = await service.card("uid-sber")
    calls_after_first = len(caller.calls)

    second = await service.card("uid-sber")

    assert second == first
    assert len(caller.calls) == calls_after_first


async def test_exhausted_budget_refuses_search_before_mcp() -> None:
    """Исчерпанная доля поиска — наша доменная ошибка с задержкой, а не 429 от брокера."""
    caller = FakeCaller(catalog_handlers())
    budget = InstrumentsBudget(per_minute=5, search_per_minute=0)

    with pytest.raises(InstrumentsBudgetExhausted) as failure:
        await catalog(caller, budget).search("SBER")

    assert failure.value.scope == "search"
    assert failure.value.retry_after >= 1
    assert caller.calls == [], "отказ происходит до обращения к MCP"


async def test_search_cached_result_does_not_spend_budget() -> None:
    """Повторный поиск из кэша не занимает бюджет: он не тратит запрос сервиса инструментов."""
    caller = FakeCaller(catalog_handlers())
    budget = InstrumentsBudget(per_minute=2, search_per_minute=1)
    service = catalog(caller, budget)
    await service.search("SBER", kinds=("share",))

    assert budget.remaining("search") == 0
    assert await service.search("SBER", kinds=("share",)) != []


async def test_search_share_leaves_the_check_reserve() -> None:
    """30 поисков из 90 оставляют проверке 60 вызовов, а 31-й поиск отклоняется доменной ошибкой."""
    caller = FakeCaller(catalog_handlers())
    budget = InstrumentsBudget(per_minute=90, search_per_minute=30)
    service = catalog(caller, budget)

    for number in range(30):
        await service.search(f"бумага-{number}")

    assert budget.remaining(CHECK) == 60
    with pytest.raises(InstrumentsBudgetExhausted) as failure:
        await service.search("бумага-31")
    assert failure.value.scope == SEARCH
    assert budget.remaining(CHECK) == 60, "поиск не вытесняет резерв проверки"


async def test_search_cache_is_bounded() -> None:
    """Кэш поиска ограничен по числу записей: старые ключи вытесняются, а не растут бесконечно."""
    caller = FakeCaller(catalog_handlers())
    budget = InstrumentsBudget(per_minute=10_000, search_per_minute=9_000)
    service = catalog(caller, budget)

    for number in range(MAX_SEARCH_CACHE_ENTRIES + 5):
        await service.search(f"бумага-{number}")

    assert len(service._searches) == MAX_SEARCH_CACHE_ENTRIES
    assert "бумага-0|share,etf,bond" not in service._searches, "самая старая запись вытеснена"
    assert f"бумага-{MAX_SEARCH_CACHE_ENTRIES + 4}|share,etf,bond" in service._searches


async def test_card_cache_is_bounded() -> None:
    """Кэш карточек тоже ограничен: uid — сырой ключ, и без предела он рос бы бесконечно."""

    def card_handler(arguments: Mapping[str, Any]) -> Any:
        uid = arguments["instrumentId"]
        return {
            "instrumentUid": uid,
            "ticker": uid,
            "name": uid,
            "instrumentKind": "INSTRUMENT_TYPE_SHARE",
            "apiTradeAvailableFlag": True,
            "tradingStatus": "SECURITY_TRADING_STATUS_NORMAL_TRADING",
            "lot": 1,
            "currency": "rub",
        }

    handler = card_handler
    caller = FakeCaller(
        {"invest_get_share": handler, "invest_get_etf": handler, "invest_get_bond": handler}
    )
    budget = InstrumentsBudget(per_minute=10_000, search_per_minute=9_000)
    service = catalog(caller, budget)

    for number in range(MAX_CARD_CACHE_ENTRIES + 3):
        await service.card(f"uid-{number}")

    assert len(service._cards) == MAX_CARD_CACHE_ENTRIES
    assert "uid-0" not in service._cards, "самая старая карточка вытеснена"
    assert f"uid-{MAX_CARD_CACHE_ENTRIES + 2}" in service._cards


async def test_expired_search_cache_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    """Истёкшие записи удаляются при обращении, а не остаются в памяти процесса."""
    from app.instruments import service as instruments_service

    clock = {"now": 0.0}
    monkeypatch.setattr(instruments_service, "_now", lambda: clock["now"])
    caller = FakeCaller(catalog_handlers())
    service = catalog(caller)

    await service.search("старая")
    assert "старая|share,etf,bond" in service._searches

    clock["now"] = SEARCH_TTL_SECONDS + 1
    await service.search("новая")

    assert len(service._searches) == 1, "истёкшая запись удалена"
    assert "старая|share,etf,bond" not in service._searches


def test_allowed_kinds_are_declared_in_catalog_order() -> None:
    """Разрешённые классы перечислены в одном месте: ими ограничены и ручка, и сервис."""
    assert ALLOWED_KINDS == ("share", "etf", "bond")

async def test_search_puts_shares_and_etfs_before_bonds() -> None:
    """Акции и фонды — раньше облигаций.

    Брокер отдаёт выдачу подряд, и по запросу «SBER» облигации оказывались выше акции;
    экран заявки работает с акциями и фондами, поэтому они идут первыми, а порядок
    внутри класса остаётся брокерским.
    """

    def mixed(_arguments: Mapping[str, Any]) -> Any:
        def row(uid: str, ticker: str, kind: str) -> dict[str, Any]:
            return {
                "uid": uid,
                "ticker": ticker,
                "classCode": "TQCB" if kind.endswith("BOND") else "TQBR",
                "name": ticker,
                "instrumentKind": kind,
                "apiTradeAvailableFlag": True,
                "blockedTcaFlag": False,
                "forQualInvestorFlag": False,
                "weekendFlag": False,
            }

        return {
            "instruments": [
                row("uid-bond", "SU26238RMFS4", "INSTRUMENT_TYPE_BOND"),
                row("uid-etf", "TMOS", "INSTRUMENT_TYPE_ETF"),
                row("uid-share", "SBER", "INSTRUMENT_TYPE_SHARE"),
                row("uid-share-2", "SBERP", "INSTRUMENT_TYPE_SHARE"),
            ]
        }

    handlers = catalog_handlers()
    handlers["invest_find_instrument"] = mixed

    found = await catalog(FakeCaller(handlers)).search("SBER")

    assert [item.kind for item in found] == ["share", "share", "etf", "bond"]
    assert [item.ticker for item in found] == ["SBER", "SBERP", "TMOS", "SU26238RMFS4"]

async def test_favorites_without_uid_are_resolved_by_search() -> None:
    """Живой ответ избранного: только тикер, режим, имя и класс — без uid и флагов.

    Каталог раньше отбрасывал такие строки, и в песочнице избранное приходило пустым,
    хотя бумаги в нём есть (нашёл e2e-прогон 30.11). Теперь uid добирается поиском.
    """

    def favorites_like_broker(_arguments: Mapping[str, Any]) -> Any:
        return {
            "favoriteInstruments": [
                {"ticker": "SBER", "classCode": "TQBR", "name": "Сбербанк", "instrumentKind": "INSTRUMENT_TYPE_SHARE"},
                {"ticker": "SU26238RMFS4", "classCode": "TQOB", "name": "ОФЗ 26238", "instrumentKind": "INSTRUMENT_TYPE_BOND"},
            ]
        }

    handlers = catalog_handlers()
    handlers["invest_get_favorite_instruments"] = favorites_like_broker
    caller = FakeCaller(handlers)

    found = await catalog(caller).favorites()

    assert [item.ticker for item in found] == ["SBER", "SU26238RMFS4"]
    assert all(item.instrument_uid for item in found), "у каждой строки есть uid для карточки"
    assert [item.kind for item in found] == ["share", "bond"]
    assert any(name == "invest_find_instrument" for name, _ in caller.calls), "uid добирается поиском"
