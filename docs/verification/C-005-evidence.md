# C-005-COLLECTOR-LAYOUT — доказательства

Дата: 20.11.2026. Изменение: [C-005-COLLECTOR-LAYOUT](../../.grace/changes/archive/C-005-COLLECTOR-LAYOUT/spec.xml).

## Что изменено

- Модули сборщика переехали из `backend/app/collector/` в `tools/collector/`:
  `store.py`, `service.py`, `__main__.py`, `__init__.py`.
- Запуск: `python3 -m tools.collector [--once] [--env-file PATH]` из корня репозитория.
- `tools/collector/__init__.py` добавляет `backend` в `sys.path`: инструмент использует общий
  `app.market.snapshot`, `app.mcp.client`, `app.config`, `app.logging_setup` — копирования кода нет.
- `backend/pyproject.toml`: `pythonpath = [".", ".."]`, поэтому тесты сборщика остаются в общем
  прогоне `cd backend && pytest -q`.
- `deploy/tinvest-collector.service`: `WorkingDirectory=/opt/tinvest`,
  `ExecStart=/opt/tinvest/.venv/bin/python -m tools.collector`.
- `docs/collector.md` и `README.md` обновлены; путь БД по умолчанию — `var/orderbook.sqlite`.
- Durable-граф: `M-ORDERBOOK-STORE` и `M-ORDERBOOK-COLLECTOR` сохранены, изменены только `Path`.

Поведение не менялось: интервал, дедупликация по `instrument + exchange_ts`, схема SQLite и логи те же.
Контракт `/check` и `/orders` не затрагивался; API сборщик не импортирует.

## Гейты

```text
python3 -m tools.collector --help
usage: __main__.py [-h] [--once] [--env-file ENV_FILE]

cd backend && pytest -q tests/test_collector_store.py tests/test_collector_service.py
9 passed

cd backend && pytest -q
183 passed

grace lint --path . --change C-005-COLLECTOR-LAYOUT --assertions target --run-commands
3/3 commands passed; Errors: 0
```

## Проверка отделения от приложения

```text
grep -rn "app.collector" backend/app tools  -> пусто
backend/app/collector                        -> отсутствует
```

Удаление `tools/collector` не влияет на API: единственные зависимости — общие модули `app.*`,
которые приложение использует само.
