# Каталог инструментов T-Invest: что API отдаёт и чего в нём нет

**Статус:** исследование · **Дата фактов:** 30.11.2026 · **Владелец:** @yato21

Основание для C-024. Источники: документация T-Invest API (методы и FAQ, зеркало `tinkoff.github.io/investAPI`)
и наш сгенерированный вызовом `tools/list` справочник `reference/mcp/MCP-tools-sandbox.md` (сервер
`t-invest-mcp-server` v1.51.2). Где утверждение есть только у нас в коде — это помечено.

## 1. Поиск и признаки доступности

`FindInstrument(query, instrument_kind, api_trade_available_flag)` → `InstrumentShort[]`
([методы InstrumentsService](https://tinkoff.github.io/investAPI/instruments/), MCP: `invest_find_instrument`).

| Поле | Смысл |
| --- | --- |
| `uid`, `position_uid`, `figi`, `isin` | идентификаторы; в T-Invest основным считается `uid` ([FAQ](https://tinkoff.github.io/investAPI/faq_instruments/)) |
| `ticker`, `class_code` | торговая связка, по ней работает id `TICKER_CLASSCODE` |
| `name` | человеческое имя бумаги |
| `instrument_type`, `instrument_kind` | класс актива |
| `api_trade_available_flag` | **торгуется ли через API** |
| `for_qual_investor_flag` | только для квалифицированных инвесторов |
| `for_iis_flag` | доступен для ИИС |
| `weekend_flag` | торгуется по выходным |
| `blocked_tca_flag` | инструмент заблокирован |

**Важно:** `InstrumentShort` **не содержит лотности и шага цены**. Их даёт карточка инструмента
(`ShareBy`/`BondBy`/`EtfBy`, MCP: `invest_get_share`/`invest_get_bond`/`invest_get_etf`), то есть выбор
бумаги — это два вызова: поиск и карточка. Лотность в нашем коде уже кэшируется на час
(`TTL_BY_TOOL`: `invest_get_share`/`invest_get_bond` — 3600 с).

### 1.1 Что выяснилось про сам MCP-сервер (в документации API этого нет)

Эти факты пришли из описаний `tools/list` (`reference/mcp/mcp-tools-sandbox.json`) и проверены при
реализации C-024 — в REST/gRPC-документации параметра `responseView` не существует, это особенность
серверной обёртки:

- **`responseView` обязателен по смыслу.** Без него `invest_find_instrument` режет ответ до имени и uid:
  чтобы получить тикер, класс, лотность и признаки доступности, надо запросить
  `["BASE", "IDENTIFIERS", "STATIC_DATA", "TRADING_FLAGS"]`. Карточки (`invest_get_share` и родственные)
  тоже принимают `responseView`.
- `invest_get_share` / `invest_get_bond` / `invest_get_etf` требуют `instrumentId` и `idType`,
  значение — `INSTRUMENT_ID_TYPE_UID`; параметр `classCode` у них помечен deprecated.
- `invest_get_trading_statuses` принимает `instrumentId` **массивом** строк: `{"instrumentId": [uid]}`.
- `invest_get_favorite_instruments` вызывается без аргументов (группу можно передать, но нам не нужно).

## 2. «Весь каталог» против «доступно через API»

`InstrumentStatus` ([enums](https://tinkoff.github.io/investAPI/instruments/#instrumentstatus)):

- `INSTRUMENT_STATUS_BASE` — базовый список, **инструменты, доступные для торговли через TINKOFF INVEST API** (значение по умолчанию);
- `INSTRUMENT_STATUS_ALL` — список всех инструментов.

FAQ формулирует прямо: чтобы получить доступные для торговли инструменты, надо передать
`instrument_status = INSTRUMENT_STATUS_BASE` ([FAQ по инструментам](https://tinkoff.github.io/investAPI/faq_instruments/)).
Заодно там сказано учитывать расписание торгов и торговый статус инструмента.

## 3. Доступность конкретному клиенту

- `GetUserInfo` (MCP: `invest_get_user_info`) отдаёт тариф, премиум-статус, **статус квалифицированного
  инвестора и категории инструментов, одобренные клиенту**, код уровня риска. Квалификация требуется для
  части сложных инструментов — иностранных акций и структурных продуктов.
- `for_qual_investor_flag` у инструмента — обратная сторона того же признака.

Вывод: «доступные пользователю» **вычислимо** пересечением одобренных категорий клиента и признака
`for_qual_investor_flag`, а не угадывается.

## 4. Избранное клиента

`GetFavorites` (MCP: `invest_get_favorite_instruments`, с необязательной группой) возвращает список
избранного клиента: `figi`, `ticker`, `class_code`, `isin`, `instrument_type`, `otc_flag`,
`api_trade_available_flag`, `instrument_kind`. `EditFavorites` меняет список, **не больше 100 инструментов
за вызов** (ошибка `30091`), и валюту надо добавлять через инструмент с лотностью 1: у доллара с
лотностью 1000 и 1 **разные** FIGI ([FAQ](https://tinkoff.github.io/investAPI/faq_instruments/)).

## 5. Торговый статус

`GetTradingStatuses(instrumentId)` (MCP: `invest_get_trading_statuses`) даёт состояние сессии и **какие
типы заявок принимаются** (лимит, маркет, bestprice); в FAQ рекомендовано проверять до выставления
заявки. Значения — enum `SecurityTradingStatus` (нормальная торговля, аукционы, перерыв, сессия закрыта и
другие, 17 значений).

## 6. Лимиты — главное ограничение для поиска

[Лимитная политика](https://tinkoff.github.io/investAPI/limits/): **сервис инструментов — 200 unary-запросов
в минуту (gRPC) / 100 (REST)**, причём лимит считается **суммарно по всем методам сервиса** и **по всем
счетам пользователя**. Превышение лимита с одного IP возможно при >1000 запросов в минуту.

Следствие для нас: поиск по буквам ест тот же лимит, что и наша проверка (`invest_get_share`,
`invest_get_trading_statuses`, `invest_get_brand` — всё это сервис инструментов). В нашем коде
(`backend/app/mcp/client.py`) есть TTL-кэш и повтор после 429, но **общего счётчика/лимитера нет** — это
пробел, который C-024 обязана закрыть.

## 7. Песочница: что работает, а что нет

Из [FAQ песочницы](https://tinkoff.github.io/investAPI/faq_sandbox/):

- для исполнения заявок используются **реальные биржевые данные**, поэтому исполнение зависит от
  активности рынка (низколиквидная бумага может не исполниться);
- **не считаются** дополнительные показатели счёта, **ставки риска и размер гарантийного обеспечения**;
- шорты эмулируются без расчёта; счёт песочницы может исчезнуть, восстановление не гарантируется.

Следствие: флаг ГО в песочнице опирается на данные, которых там нет, поэтому фьючерсы в MVP не берём.

## 8. Чего в API нет

- **Опционы через API не торгуются**: «Торговля опционами через API в данный момент не доступна»
  ([FAQ](https://tinkoff.github.io/investAPI/faq_instruments/)) — предлагать их в выборе нельзя.
- **Логотипов и брендовых цветов нет**: `Brand` — это `uid`, `name`, `description`, `info`, `company`,
  `sector`, `country_of_risk`. Наша карта фирменных цветов (`lib/brand.ts`) — рукописная на шесть бумаг;
  для каталога нужен цвет, выводимый из тикера, и буквенный логотип остаётся.
- **Лотности в поиске нет** (см. §1).

## 9. Что уже есть у нас (проверено по коду)

| Что | Где |
| --- | --- |
| MCP-инструменты `invest_find_instrument`, `invest_get_favorite_instruments`, `invest_get_user_info`, `invest_get_trading_statuses` есть в справочнике и в allowlist агента расследования | `reference/mcp/MCP-tools-sandbox.md`, `backend/app/llm/catalog.py` |
| Контракт проверки уже требует `lotSize` и `tickSize` в ответе | `backend/contract/check.schema.json`, `InstrumentInfo` |
| Отправка заявки принимает `instrumentUid` либо `ticker_classCode` | `backend/app/orders/send.py` |
| Кэш по инструментам: карточка 3600 с, торговые статусы 5 с | `backend/app/mcp/client.py`, `TTL_BY_TOOL` |
| Лимитера на сервис инструментов нет | там же |
| Заглушка списка бумаг и оформление: `api/instruments.ts`, `lib/brand.ts` | `frontend/src` |
