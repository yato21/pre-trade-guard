# fix: воспроизводимость окружения

Дата: 26.11.2026. Прямое исправление дефекта, без бандла `C-*`: по `AGENTS.md` прямое
исправление допустимо по прямой просьбе человека. Поведение продукта не меняется — меняются
способ установки и механизм остановки приложения.

## Дефект

`backend/pyproject.toml` держал диапазоны без верхней границы (`fastapi>=0.115`), не объявлял
`uvicorn` и dev-зависимости и не имел `[build-system]`. Следствия:

- свежая установка ставила FastAPI новее 0.115, где `app.add_event_handler` удалён —
  приложение не импортируется, четыре API-теста не собираются;
- команда из README и `docs/ops.md` (`python3 -m uvicorn app.main:app`) падала
  с `ModuleNotFoundError: No module named 'uvicorn'`;
- `pip install -e` не работал вообще: не было `[build-system]`;
- транзитивные версии не были закреплены: на одной машине в один день `anyio` и `certifi`
  приходили разные.

## Что изменено

- точные пины runtime-зависимостей и dev-extra (`pytest`, `pytest-asyncio`);
- `backend/constraints.txt` — полный набор версий, включая транзитивные;
- `uvicorn==0.34.0` в зависимостях: его запускают README и `docs/ops.md`;
- `app.add_event_handler("shutdown", …)` → `lifespan=`, поведение то же;
- `REPO_ROOT` переопределяется `TINVEST_REPO_ROOT`, `BACKEND_ROOT` вынесен в `config.py`,
  `contract_schema` больше не считает путь к контракту сам.

## Прогон в чистом venv

```text
python3 -m venv .venv
.venv/bin/pip install -e 'backend[dev]' -c backend/constraints.txt   → exit 0
.venv/bin/python -c "import app, app.llm.client, uvicorn"  (cwd=/)   → ok
cd backend && ../.venv/bin/python -m pytest -q                       → 241 passed
```

Транзитивные версии после установки: `anyio==4.16.0`, `certifi==2026.11.20` — те же, что
в `constraints.txt`.

## Гейты

```text
cd backend && python3 -m pytest -q        → 241 passed
cd frontend && npx vitest run             → 8 files, 60 tests passed
python3 scripts/check_no_advice.py        → 0 совпадений
grace lint --path . --failOn errors       → 0 ошибок, 28 предупреждений
```

## Ограничения

- Пакет рассчитан на editable-установку из репозитория: `certs/` и `contract/` считаются
  от корня. Для не-editable установки задаётся `TINVEST_REPO_ROOT`.
- `requires-python` оставлен `>=3.13,<3.16` — как в утверждённом `archive/C-001-R2/plan.xml`.
  Текст спеки там же говорит, что 3.14 и 3.15 «не берутся»; расхождение плана и спеки —
  предмет отдельной правки, а не тихого изменения в этом фиксе.
