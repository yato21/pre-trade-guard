# Сценарий снаружи: проверка → отправка → статус

**Статус:** действует · 28.11.2026 · владелец @yato21 · изменение C-009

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

## Коды и ошибки

| Код | Когда | Что значит |
| --- | --- | --- |
| 200 | проверка прошла | ответ по контракту |
| 409 | заявка отклонена проверкой | тело содержит конверт ошибки с `code` |
| 422 | тело запроса не по схеме | `details` перечисляет поля |
| 503 | песочница недоступна | `MCP_UNAVAILABLE`, включая закрытые торги |

## CORS

Список разрешённых origin задаётся переменной окружения `CORS_ORIGINS` (через запятую). Пустое
значение означает «CORS выключен»: по умолчанию сервис чужие origin не разрешает. Применяется при
старте процесса.

```bash
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173 uvicorn app.main:app
```

Коллекция Postman с теми же четырьмя шагами: `docs/api/t-invest-guard.postman_collection.json`.
