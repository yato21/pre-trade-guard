# Сценарий снаружи: проверка → отправка → статус

**Статус:** действует · 30.11.2026 · владелец @yato21 · изменения C-009, C-024

Здесь всё, что нужно внешнему клиенту: он работает с сервисом без нашего интерфейса. Адреса живут
под версией `/v1`; прежние адреса без версии отвечают так же и помечены устаревшими — они исчезнут
по отдельному решению.

## Переменные

| Переменная | Что это | Пример |
| --- | --- | --- |
| `BASE` | адрес сервиса | `http://127.0.0.1:8000` |
| `ACCOUNT` | идентификатор счёта из `/v1/accounts` | `8babf739-…` |
| `TICKER`, `CLASS` | бумага и режим торгов | `SBER`, `TQBR` |

## 1. Счёт

```bash
curl -s "$BASE/v1/accounts" | jq
```

Ответ — список счетов; возьмите `id` первого.

## 2. Проверка заявки

```bash
curl -s -X POST "$BASE/v1/check" \
  -H "Content-Type: application/json" \
  -d '{
    "accountId": "'"$ACCOUNT"'",
    "instrument": {"ticker": "'"$TICKER"'", "classCode": "'"$CLASS"'"},
    "direction": "buy",
    "quantity": 10,
    "orderType": "limit",
    "price": "300.15",
    "depth": 50,
    "horizonMinutes": 5
  }' | jq '{contractVersion, latencyMs, flags: [.flags[].id], alternative, execution}'
```

Что смотреть: `flags[].id` — какие проверки сработали, `execution.is.totalRub` — полные издержки,
`alternative.best` — цена и очередь, `anomalies[].kind` — аномалии, `dividends.nearest` — ближайший
дивиденд.

Текста флагов может не быть: поле `message` необязательное, числа приходят всегда. Клиент, который
строит свои формулировки, читает `values`.

## 3. Отправка заявки

```bash
curl -s -X POST "$BASE/v1/orders" \
  -H "Content-Type: application/json" \
  -d '{
    "accountId": "'"$ACCOUNT"'",
    "instrument": {"ticker": "'"$TICKER"'", "classCode": "'"$CLASS"'"},
    "direction": "buy",
    "quantity": 10,
    "orderType": "limit",
    "price": "300.15"
  }' | jq
```

Отправка в песочницу: заявка не уходит на биржу. Вне торговых часов ответ будет ошибкой
`MCP_UNAVAILABLE` — это ожидаемо, а не дефект клиента.

## 4. Разбор аномалии моделью (необязательно)

```bash
curl -s -X POST "$BASE/v1/check/investigate" \
  -H "Content-Type: application/json" \
  -d @request.json | jq '{degraded, reason, facts: [.facts[].tool], text}'
```

Тот же запрос, что и `/v1/check`. Если аномалий нет, модель не вызывается вовсе: ответ приходит с
пустым списком аномалий и честным пояснением.

## 5. Каталог и журнал

`GET /v1/instruments?query=&kinds=&limit=` — поиск доступных бумаг (пустой `query` — избранное),
`GET /v1/instruments/{uid}` — лот, шаг цены и торговый статус. Журнал: `POST /v1/journal/events`,
`GET /v1/journal/export.csv`, `GET /v1/journal/summary`; выгрузка и сводка по умолчанию выключены.

## Коды и ошибки

| Код | Когда | Что значит |
| --- | --- | --- |
| 200 | проверка прошла | ответ по контракту |
| 403 | клиент без квалификации | `QUALIFICATION_RESTRICTED`, тело без цены и метрик бумаги |
| 404 | нет бумаги или счёта; выгрузка/сводка журнала выключены | `INSTRUMENT_NOT_FOUND`, `ACCOUNT_NOT_FOUND`, `JOURNAL_EXPORT_DISABLED` |
| 409 | отказ брокера или бумага недоступна для API | `ORDER_REJECTED`, `INSTRUMENT_NOT_TRADABLE` |
| 422 | тело не по схеме, класс не поддержан, цена вне коридора | `INVALID_REQUEST`, `UNSUPPORTED_INSTRUMENT_CLASS`, `PRICE_OUT_OF_BOUNDS`; `details` перечисляет поля |
| 429 | исчерпан бюджет сервиса инструментов | `INSTRUMENTS_BUDGET_EXHAUSTED`, заголовок `Retry-After` |
| 500 | внутренняя ошибка | `INTERNAL` |
| 503 | песочница недоступна | `MCP_UNAVAILABLE`, включая закрытые торги |
| 504 | таймаут MCP | `MCP_TIMEOUT` |

## CORS

Список разрешённых origin задаётся переменной окружения `CORS_ORIGINS` (через запятую). Пустое
значение означает «CORS выключен»: по умолчанию сервис чужие origin не разрешает. Применяется при
старте процесса.

```bash
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173 uvicorn app.main:app
```

Коллекция Postman с теми же четырьмя шагами: `docs/api/t-invest-guard.postman_collection.json`.
