# -*- coding: utf-8 -*-
"""Генерация MCP-tools-sandbox.md: русские описания + структура из mcp-tools-sandbox.json."""
import json

RU = {
"invest_create_favorite_group": "Создаёт именованную группу избранных инструментов, возвращает её ID (нужен для удаления и других операций с группами).",
"invest_delete_favorite_group": "Удаляет группу избранного по ID; необратимо. ID берётся из создания группы или списка групп.",
"invest_edit_favorite_instruments": "Добавляет (ADD) или удаляет (DEL) инструменты в избранном, возвращает обновлённый список группы. UID инструментов — из invest_find_instrument.",
"invest_find_instrument": "Поиск инструментов по свободному тексту (тикер, название). Фильтры: класс актива (instrumentKind) и только торгуемые через API (apiTradeAvailableFlag).",
"invest_get_asset": "Актив по идентификатору — «над-сущность» (компания, индекс): имя, тип, бренд и список связанных инструментов.",
"invest_get_asset_fundamentals": "Фундаментал по активу: капитализация, P/E, P/B, P/S, EV/EBITDA, ROE, ROA, ROIC, маржа, рост выручки и EPS, долговая нагрузка, дивиденды.",
"invest_get_bond_accrued": "НКД по облигации за период: накопленный купонный доход по дням, в процентах и в валюте номинала — для расчёта полной цены покупки.",
"invest_get_bond_events": "Календарь событий облигации: купоны, оферты/call-опционы, погашения, конвертации. Фильтр по типу события.",
"invest_get_brand": "Бренд по ID: имя, сектор, компания, страна. UID бренда приходит в ответе invest_get_asset.",
"invest_get_dfa": "ЦФА (цифровой финансовый актив) по идентификатору: дата погашения, структура купона, состав базовых активов, флаги торговли.",
"invest_get_favorite_groups": "Список групп избранного. Можно узнать, в каких группах лежат заданные инструменты, и исключить группы по ID.",
"invest_get_favorite_instruments": "Избранные инструменты пользователя; при желании — только внутри указанной группы.",
"invest_get_forecast": "Прогнозы аналитиков по инструменту: таргеты отдельных инвестдомов и консенсус (средний/мин/макс таргет, рекомендация, потенциал изменения цены).",
"invest_get_insider_deals": "Сделки инсайдеров эмитента: направление, цена, объём и роль человека (топ-менеджер, совет директоров, крупный акционер). Пагинация по курсору.",
"invest_get_instrument_reports": "Календарь публикации отчётности: даты, финансовый период (год и номер), тип отчёта — квартальный, полугодовой, годовой.",
"invest_get_risk_rates": "Ставки риска по инструментам (long и short) по категориям уровня риска — оценка маржинальных требований перед плечом.",
"invest_get_share_dividends": "Дивиденды по акции за период: размер на акцию, дата выплаты, последняя дата покупки для получения, дата фиксации, доходность, цена закрытия.",
"invest_get_trading_schedule": "Расписание торгов за период: торговые и неторговые дни с интервалами сессий (премаркет, основная). Без параметра exchange — сразу по всем биржам.",
"invest_list_assets": "Список активов с фильтрами по статусу и типу инструмента.",
"invest_list_bonds": "Полный каталог облигаций; INSTRUMENT_STATUS_BASE — только торгуемые через API, ALL — весь каталог. Есть фильтры по погашению, купону, номиналу, валюте.",
"invest_list_brands": "Бренды постранично (paging.limit / paging.pageNumber); в ответе есть totalCount — можно посчитать число страниц.",
"invest_list_consensus_forecasts": "Консенсус-прогнозы аналитиков постранично: таргеты на 12 месяцев (low/high/best), число рекомендаций buy/hold/sell и итоговая рекомендация.",
"invest_list_countries": "Справочник стран с кодами ISO alpha-2 и alpha-3.",
"invest_list_currencies": "Полный список валютных инструментов; фильтр по статусу доступности. Ответ большой — ограничивайте responseView.",
"invest_list_dfas": "Полный список ЦФА с параметрами выпуска; фильтры по погашению, купону, номиналу, валюте.",
"invest_list_etfs": "Полный список ETF; INSTRUMENT_STATUS_BASE — только торгуемые через API. Ответ большой — используйте responseView.",
"invest_list_futures": "Полный список фьючерсов; фильтры по типу, базовому активу, датам экспирации, валюте.",
"invest_list_indicatives": "Индикативные инструменты: индексы (например IMOEX) и товарные бенчмарки — неторгуемые ориентиры цены.",
"invest_list_options": "Опционы по базовому активу; фильтр по базовому инструменту (лучше ticker_classCode, например SBER_TQBR), asset UID или position UID.",
"invest_list_shares": "Полный список акций; фильтр по статусу доступности. Ответ большой — используйте responseView.",
"invest_list_structured_notes": "Полный список структурных нот (СП); фильтры по типу актива, валюте, погашению, номиналу.",
"invest_get_last_trades": "Последние обезличенные сделки по инструменту за последний час. Важно: смотрите priceCurrency — для фьючерсов это пункты («pt»), а не валюта.",
"invest_get_market_values": "Рыночные метрики по списку инструментов; без параметра values возвращаются все типы. Смотрите priceCurrency — может быть «pt» (пункты).",
"invest_get_orderbook": "Биржевой стакан (глубина рынка): depth задаёт число уровней (1–50). Смотрите priceCurrency — может быть «pt» (пункты).",
"invest_get_tech_analysis": "Технические индикаторы: BB, EMA, RSI, MACD, SMA. Важно: для фьючерсов и облигаций значения в биржевых пунктах, а не в валюте.",
"invest_get_trading_statuses": "Текущий торговый статус инструментов и какие типы заявок принимаются (лимит, маркет, bestprice). Проверять до выставления заявки.",
"invest_get_blocked_guarantee": "Валютные позиции, заблокированные как гарантийное обеспечение по фьючерсам, по брокерскому счёту.",
"invest_get_operations": "Операции по счёту постранично: фильтры по периоду, типам операции и статусу, пагинация по курсору.",
"invest_get_portfolio": "Портфель по счёту: общая стоимость, метрики доходности и детализация по каждой позиции.",
"invest_get_positions": "Позиции по счёту: деньги, заблокированные средства, бумаги, фьючерсы, опционы.",
"invest_cancel_order": "Отменяет активную заявку по orderId; необратимо — заявка сразу снимается из стакана.",
"invest_create_order": "Создаёт и отправляет заявку: лимитную, рыночную или bestprice (см. invest_get_order_price перед выставлением).",
"invest_get_max_lots": "Доступные лимиты покупки и продажи в лотах для инструмента и счёта; без цены считаются по текущему стакану.",
"invest_get_order_price": "Предварительная стоимость лимитной заявки: сумма, комиссии и специфика инструмента (НКД для облигаций, начальная маржа для фьючерсов).",
"invest_get_order_state": "Текущее состояние одной заявки по её биржевому идентификатору.",
"invest_get_orders": "Активные заявки по счёту; фильтры по периоду и статусу исполнения.",
"invest_replace_order": "Изменяет активную заявку; idempotencyKey защищает от двойной замены при повторе.",
"invest_list_signals": "Торговые сигналы с фильтрами по инструменту, направлению, стратегии и периоду: целевая цена, стоп-лосс, вероятность, статус жизненного цикла (активен/закрыт).",
"invest_list_strategies": "Торговые стратегии (fundamental / technical / community): число активных и всех сигналов, статистика доходности — за всё время и за последний год.",
"invest_cancel_stoporder": "Отменяет активную стоп-заявку по stopOrderId; необратимо.",
"invest_create_stoporder": "Создаёт стоп-заявку (тейк-профит, стоп-лосс, стоп-лимит); срабатывает при достижении stopPrice. Для трейлинг-тейка обязателен trailingData.",
"invest_get_stoporders": "Список стоп-заявок по брокерскому счёту.",
"invest_get_broker_account_margin": "Маржинальные метрики счёта: ликвидная стоимость портфеля, уровень достаточности средств (портфель / начальная маржа), маржинальные требования — оценка риска принудительного закрытия.",
"invest_get_user_info": "Профиль пользователя: тариф, премиум-статус, статус квалифицированного инвестора, одобренные категории инструментов, код уровня риска.",
"invest_list_broker_accounts": "Устарел — используйте invest_list_accounts. Список брокерских счетов; фильтр ACCOUNT_STATUS_OPEN оставит только активные.",
"invest_get_bond": "Облигация по идентификатору: дата погашения, структура купона, номинал, флаги торговли, рыночные данные. Для TICKER обязателен classCode.",
"invest_get_currency": "Валютный инструмент по идентификатору: номинал, флаги торговли, рыночные данные. Для TICKER обязателен classCode.",
"invest_get_etf": "ETF по идентификатору: валюта фонда, флаги торговли, рыночные данные. Для TICKER обязателен classCode.",
"invest_get_future": "Фьючерс по идентификатору: дата экспирации, даты торговли, базовый актив, флаги торговли.",
"invest_get_news": "Новости постранично: заголовок, полный текст, краткое содержание, связанные инструменты, признак важности. Фильтр по инструменту, пагинация по курсору.",
"invest_get_option": "Опцион по идентификатору: страйк, дата экспирации, put/call, тип выплаты, стиль исполнения, тип расчётов, флаги торговли.",
"invest_get_share": "Акция по идентификатору: номинал, флаги торговли, рыночные данные. Для TICKER обязателен classCode.",
"invest_get_structured_note": "Структурная нота по идентификатору: тип актива, номинал, дата погашения, флаги торговли и список базовых активов.",
"invest_get_candles": "Исторические свечи: период from/to (ISO 8601 UTC), interval, limit (отсчёт назад от to), candleSourceType. Обязательно смотрите priceCurrency — может быть «pt».",
"invest_list_accounts": "Все счета (брокерские и банковские) одним вызовом; по банковским дополнительно приходят остатки. Фильтр ACCOUNT_STATUS_OPEN действует только на брокерские.",
"invest_close_sandbox_account": "Закрывает счёт песочницы и удаляет все его позиции; необратимо. Доступно только на sandbox-эндпоинте.",
"invest_deposit_sandbox_account": "Пополняет счёт песочницы виртуальными деньгами и возвращает баланс; реальных денег не касается. Только на sandbox-эндпоинте.",
"invest_open_sandbox_account": "Открывает новый счёт песочницы и возвращает accountId; реальных денег не касается. Только на sandbox-эндпоинте.",
}

GROUPS = [
 ("Инструменты и справочники", ["invest_find_instrument","invest_list_shares","invest_list_bonds","invest_list_etfs","invest_list_futures","invest_list_options","invest_list_currencies","invest_list_dfas","invest_list_structured_notes","invest_list_indicatives","invest_list_assets","invest_list_brands","invest_list_countries","invest_get_share","invest_get_bond","invest_get_etf","invest_get_future","invest_get_option","invest_get_currency","invest_get_dfa","invest_get_structured_note","invest_get_asset","invest_get_brand","invest_get_trading_schedule","invest_get_trading_statuses"]),
 ("Фундаментал, события, аналитика", ["invest_get_asset_fundamentals","invest_get_instrument_reports","invest_list_consensus_forecasts","invest_get_forecast","invest_get_insider_deals","invest_get_news","invest_get_share_dividends","invest_get_bond_accrued","invest_get_bond_events","invest_get_risk_rates"]),
 ("Рыночные данные", ["invest_get_candles","invest_get_last_trades","invest_get_orderbook","invest_get_market_values","invest_get_tech_analysis"]),
 ("Счёт, портфель, маржа", ["invest_list_accounts","invest_list_broker_accounts","invest_get_user_info","invest_get_portfolio","invest_get_positions","invest_get_operations","invest_get_broker_account_margin","invest_get_blocked_guarantee"]),
 ("Торговля", ["invest_create_order","invest_replace_order","invest_cancel_order","invest_get_orders","invest_get_order_state","invest_get_order_price","invest_get_max_lots","invest_create_stoporder","invest_cancel_stoporder","invest_get_stoporders"]),
 ("Сигналы и стратегии", ["invest_list_strategies","invest_list_signals"]),
 ("Избранное", ["invest_get_favorite_instruments","invest_get_favorite_groups","invest_create_favorite_group","invest_delete_favorite_group","invest_edit_favorite_instruments"]),
 ("Только песочница", ["invest_open_sandbox_account","invest_deposit_sandbox_account","invest_close_sandbox_account"]),
]

import os
BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reference", "mcp")
tools = {t["name"]: t for t in json.load(open(os.path.join(BASE, "mcp-tools-sandbox.json")))}

L = ["# T-Invest MCP — фактический список инструментов\n",
"Получено вызовом `tools/list` к `https://sandbox-invest-public-api.tbank.ru/mcp`.",
"Сервер: `t-invest-mcp-server` **v1.51.2**, протокол `2025-06-18`, всего **68 инструментов**.",
"Сырой ответ с оригинальными (английскими) описаниями — [mcp-tools-sandbox.json](mcp-tools-sandbox.json).\n",
"**Prod и sandbox отличаются ровно тремя инструментами** (65 общих, описания совпадают):\n",
"| Только на prod | Только на sandbox |", "|---|---|",
"| `invest_deposit_broker_account` | `invest_open_sandbox_account` |",
"| `invest_get_broker_account_values` | `invest_deposit_sandbox_account` |",
"| `invest_transfer_broker_accounts` | `invest_close_sandbox_account` |",
"\nТо есть на prod — переводы между счетами и пополнение, на sandbox — управление виртуальными счетами. Всё остальное идентично: код, написанный под песочницу, переносится на боевой контур сменой URL.\n"]

seen = set()
for title, names in GROUPS:
    L.append(f"\n## {title}\n")
    L.append("| Инструмент | Что делает | Обязательные параметры |")
    L.append("|---|---|---|")
    for n in names:
        if n not in tools:
            continue
        seen.add(n)
        req = (tools[n].get("inputSchema") or {}).get("required") or []
        desc = RU.get(n) or ""
        L.append(f"| `{n}` | {desc} | {', '.join('`'+r+'`' for r in req) or '—'} |")

missing = [n for n in tools if n not in seen]
assert not missing, f"нет группы/перевода: {missing}"
assert all(RU.get(n) for n in tools), [n for n in tools if not RU.get(n)]

L.append("\n## Проверенные подводные камни\n")
L.append("- Деньги: `{\"currency\":\"rub\",\"value\":\"1000000\"}` (строковый decimal), а не `units`/`nano` — при ошибке в формате вернутся нули без сообщения.")
L.append("- `invest_get_asset_fundamentals` требует **assetUid** (из `invest_get_share` с `responseView:[\"STATIC_DATA\"]`), тикер не принимает.")
L.append("- `invest_get_tech_analysis`: обязателен `typeOfPrice` (`TYPE_OF_PRICE_CLOSE`), интервал `INDICATOR_INTERVAL_ONE_DAY`, для RSI нужен `length`.")
L.append("- `responseView` по умолчанию режет ответ: `invest_get_share` вернёт только тикер, класс и название — ни `uid`, ни `assetUid`.")
L.append("- `invest_list_broker_accounts` — deprecated, используйте `invest_list_accounts`.")
L.append("- Стримов в MCP нет: рыночные данные только снимками, подписки — через REST/gRPC-стримы T-Invest API.\n")

open(os.path.join(BASE, "MCP-tools-sandbox.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
print("ok, инструментов в таблицах:", len(seen))
