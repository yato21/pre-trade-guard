# Pre-trade guard — T-Invest «Инвест. Премаркет»

Проверка заявки до отправки на биржу: экран показывает последствия сделки в цифрах (проскальзывание по стакану, доля в портфеле, запас под ГО, комиссии и события) и предлагает варианты исполнения.

Номинация: AI-агент. Этап: SYSTEM BUILD (23.11–03.12), демо 05.12.

## Структура


```
docs/
  application.md         постановка: идея, сценарий, API-совместимость, риски
  hackathon-and-api.md   программа, MCP, грабли, лимиты API
  skills-config.md       какие скиллы стоят и почему
  setup.md               сертификаты, токен, клиент MCP, CLI
  roadmap-mvp.md         порядок изменений C-001…C-005 и открытые решения
  handoff-2026-11-14.md  состояние на конец этапа подготовки
  adr/                   решения и их основания
  research/              выгрузки по первичным источникам
backend/
  app/                   сервис /check и /orders: конфиг, MCP-клиент, снимки, проверки, HTTP, отправка
  contract/              JSON Schema запроса и ответа /check и /orders
  tests/                 pytest: контракт, снимки, расчёты, сервис, API, отправка, фикстуры
  artifacts/             замеры латентности, живой смоук и живая заявка
  pyproject.toml         Python 3.13, FastAPI, pydantic, httpx, structlog, pytest
frontend/
  src/api/               HTTP-клиент и типы контрактов /check, /orders, /accounts
  src/domain/            чистые правила: тикеры, счета, валидация, подписи, флаги
  src/hooks/             оркестрация проверки и отправки
  src/components/ui/     примитивы дизайн-системы: Button, Field, Dropdown, SegmentedControl
  src/components/CheckCard/  карточка последствий и её секции
  src/components/OrderForm.tsx  форма заявки
  package.json           React 19, Vite, TypeScript, vitest, Testing Library
tools/collector/         сборщик стакана: SQLite, async-цикл MCP, CLI (инструмент, не часть приложения)
deploy/                  systemd unit и пример env для серверного сборщика
docs/collector.md        запуск сборщика на сервере и проверка БД
src/
  tinvest_mcp.py         CLI к T-Invest MCP: list / call / info
scripts/
  fetch.sh               выгрузка страницы в текст
  gen_tools_md.py        пересборка описания инструментов MCP
reference/
  mcp/                   список 68 инструментов, документация, лимиты, токены
  github/pretrade/       обзор open-source библиотек под MVP
certs/                   бандл сертификатов (вне git)
GLOSSARY.md              термины домена
```

## Быстрый старт

```bash
cd backend && python3 -m pytest -q                     # 183 теста без живого API
cd frontend && npm ci && npx vitest run                # 60 тестов экрана
cd backend && python3 -m app.tools.bench_latency --requests 25 --fixtures-mode
```

Приложение: `cd backend && uvicorn app.main:app --reload`; `POST /check` отдаёт последствия сделки
в цифрах, `POST /orders` отправляет проверенную заявку в песочницу.

Экран: `cd frontend && npm run dev` (Vite проксирует `/check`, `/orders` и `/accounts` на
`127.0.0.1:8000`). Демо-бумага RNFT; количество задаётся в лотах. Цена лимита проверяется до
карточки, а при отсутствии немедленного исполнения карточка показывает это прямо, без фиктивного
VWAP. Рублёвая «оценка» в форме убрана: без размера лота она вводила бы в заблуждение.

Сборщик стакана запускается отдельно от API и на сервере:

```bash
python3 -m tools.collector --once                       # один проход, нужен SANDBOX_TOKEN
# постоянный цикл: python3 -m tools.collector
```

Его данные нужны следующему изменению C-004 для модели, а не экрану проверки. Серверная установка,
systemd, путь SQLite и ограничения — [docs/collector.md](docs/collector.md).

Живая заявка и доказательства C-002: [docs/verification/C-002-evidence.md](docs/verification/C-002-evidence.md).
Аудит и hardening C-003: [docs/verification/C-003-evidence.md](docs/verification/C-003-evidence.md).
Сборщик стакана C-004: [docs/collector.md](docs/collector.md) и [deploy/tinvest-collector.service](deploy/tinvest-collector.service).

Токен песочницы лежит в `.env` в корне: инструменты и приложение читают его сами, экспорт не нужен.
Для CLI `src/tinvest_mcp.py`, который ждёт `TINVEST_TOKEN`:

```bash
set -a && . ./.env && set +a && export TINVEST_TOKEN="$SANDBOX_TOKEN"

python3 src/tinvest_mcp.py info --sandbox          # handshake, версия сервера
python3 src/tinvest_mcp.py list --sandbox          # 68 инструментов
python3 src/tinvest_mcp.py call invest_get_orderbook '{"instrumentId":"SBER_TQBR","depth":10}' --sandbox
```

Требуется `certs/ca-bundle.pem` (системные CA + Russian Trusted Root CA). Файл вне git: на новой машине собрать заново из `certs/russian_trusted_root_ca.cer`.

## GRACE

В `.dsh/skills/` 25 скиллов: 15 из [osovv/grace-marketplace](https://github.com/osovv/grace-marketplace) и 10 выборочно из [mattpocock/skills](https://github.com/mattpocock/skills). Все вызываются моделью, ручных нет.

GRACE — основной процесс: `grace-init`, дальше `grace-spec` → `grace-plan` → `grace-execute`, проверки через `grace-verification`. Из mattpocock взято только то, чего в GRACE нет: исследование, PR, прототип, ревью дифа, глоссарий с ADR, передача контекста, опросник эксперту. Разбор совместимости и правила разграничения — [docs/skills-config.md](docs/skills-config.md).

CLI установлена: `grace` 4.2.1 (`bun add -g @osovv/grace-cli`). Нужна обязательно — 11 из 15 скиллов вызывают её команды, а гейты `grace lint --assertions baseline|target|final` и есть детерминированная часть методологии. На каждой машине команды ставится отдельно; версия CLI должна совпадать с версией набора скиллов.

```bash
grace status --path .                                  # состояние проекта
grace lint --path . --assertions current               # проверка перед изменениями
grace module show <M-ID> --path . --with verification  # модуль и его доказательства
```

Обновить набор mattpocock с переносом правок: `python3 scripts/install_mp_skills.py`.

## Статус

- [x] Заявка SIGNAL IN отправлена
- [ ] CONTEXT LOADED 21.11
- [x] Каркас: MCP-шлюз с кэшем
- [x] Пять флагов: проскальзывание, концентрация, ГО, затраты и события, право на сделку
- [x] Расчёты: walk-the-book, implementation shortfall, альтернативная лимитная цена
- [x] Сборщик стакана C-004: отдельный процесс, SQLite, systemd
- [ ] ML на этом шаге нет: всё считается по формулам спеки, оценки помечены `estimated`
- [x] Экран проверки заявки
- [ ] Скоринг риска на свечах
- [ ] Демо-сценарии и репетиция
