# Pre-trade guard

Проверка заявки до отправки на биржу: последствия сделки в цифрах, альтернативная цена, отправка в песочницу T-Invest. Заявка на трек SIGNAL_IN, трек «AI-агент и новый сценарий для инвестиционного бизнеса».

Стек: Python 3.13 + FastAPI, React 19 + Vite, T-Invest MCP (Streamable HTTP).

## Быстрый старт

```bash
cp .env.example .env        # вписать SANDBOX_TOKEN
# собрать certs/ca-bundle.pem — см. docs/ops.md

python3 -m pip install -e 'backend[dev]' -c backend/constraints.txt   # пины
cd backend && python3 -m pytest -q
cd backend && python3 -m uvicorn app.main:app --port 8000

cd frontend && npm ci && npx vitest run
cd frontend && npm run dev                  # Vite проксирует /check, /orders, /accounts
```

`POST /check` отдаёт последствия сделки, `POST /orders` отправляет проверенную заявку в песочницу, `GET /accounts` — счета. Контракт: [check.schema.json](backend/contract/check.schema.json).

## Документация

- [brief.md](docs/brief.md) — продукт, инварианты, стартовые значения. Начинать отсюда.
- [state.md](docs/state.md) — что работает, замеры, ограничения.
- [roadmap.md](docs/roadmap.md) — этап и следующие две недели.
- [board.md](docs/board.md) — кто чем занят.
- [product.md](docs/product.md) — зачем продукт, для кого, регуляторика.
- [ops.md](docs/ops.md) — окружение, сервер, сборщик, типовые сбои.
- [decisions/](docs/decisions/) — почему сделано так.
- [evidence/](docs/evidence/) — доказательства по изменениям.
- [demo/](docs/demo/) — сценарий демонстрации, черновая запись и факт-пакет для презентации.
- [AGENTS.md](AGENTS.md) — протокол GRACE 4 и карта навигации; [CONTRIBUTING.md](CONTRIBUTING.md) — ветки и проверки.

## Структура

```
backend/            FastAPI: market, account, execution, checks, orders, api, mcp, service
frontend/           React-клиент (reference client, заменяемый)
tools/collector/    отдельный процесс сбора стакана в SQLite
deploy/             запуск и сторож сборщика, cron
src/tinvest_mcp.py  CLI к MCP: info, list, call
reference/mcp/      выгрузки инструментов, лимитов и документации MCP
certs/              бандл сертификатов (вне git)
.grace/             GRACE 4: контекст, граф, верификация, изменения
docs/               документация (см. выше)
```

## GRACE

Процесс: `grace-spec` → `grace-plan` → `grace-execute`, проверки через `grace-verification`. CLI `grace` 4.2.1 обязательна: `grace lint --path .`, `grace status --path .`.
