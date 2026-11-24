# C-004-COLLECTOR — доказательства

Дата: 17.11.2026. Изменение: [C-004-COLLECTOR](../../.grace/changes/active/C-004-COLLECTOR/spec.xml).

## Что сделано

- `backend/app/collector/store.py`: SQLite WAL, `snapshots` + `levels`, foreign keys, индексы,
  транзакционная запись снимка и уровней, дедупликация по `instrument + exchange_ts`.
- `backend/app/collector/service.py`: один MCP-клиент на процесс, последовательный опрос
  `invest_get_orderbook` с `ttl_seconds=0`, пауза после полного прохода, обработка ошибок одной бумаги,
  graceful stop по SIGTERM/SIGINT, конфиг из env.
- `backend/app/collector/__main__.py`: `python -m app.collector [--once] [--env-file PATH]`.
- `deploy/tinvest-collector.service`: systemd, отдельный пользователь, EnvironmentFile, StateDirectory,
  Restart=always, без токена в unit.
- `deploy/collector.env.example`: только имена и безопасные значения; секрет вписывается на сервере.
- `docs/collector.md`: установка, проверка одним проходом, SQL-запросы, ограничения, backup.

## Живой один проход

С реальным `.env`, только RNFT, временная БД:

```text
{"component": "collector", "recorded": 1, "duplicates": 0, "errors": 0, "event": "collector_once"}
```

Проверка SQLite через Python (CLI sqlite3 на этой машине не установлен):

```text
snapshots = 1
levels = 100
RNFT_TQBR | 2026-11-17T16:19:36.052185Z | 2026-11-17T16:19:39.339632Z | 87.55 | 87.6
journal_mode = wal
```

100 уровней — 50 bid + 50 ask при `COLLECTOR_DEPTH=50`, как и запрошено.

## Гейты

```text
cd backend && pytest -q tests/test_collector_store.py tests/test_collector_service.py
9 passed

cd backend && pytest -q
183 passed

grace lint --path . --change C-004-COLLECTOR --assertions target --run-commands
3/3 commands passed; Errors: 0

grace lint --path . --change C-004-COLLECTOR --assertions final --run-commands
3/3 commands passed; Errors: 0

grace lint --path . --assertions current
Errors: 0
```

`systemd-analyze verify deploy/tinvest-collector.service` на этой машине ругается только на
отсутствующий `/opt/tinvest/.venv/bin/python` — это ожидаемо, unit устанавливается на сервер.
Синтаксис unit и отсутствие `SANDBOX_TOKEN` проверяются target assertions.

## Ограничения

- T-Invest не отдаёт историю стакана; данные до запуска не восстановить.
- Сборщик опрашивает непрерывно, включая закрытую сессию; одинаковый exchange timestamp отсекается.
- Ретеншн и мониторинг не входят в C-004; размер БД нужно контролировать вручную.
- Один экземпляр на БД; systemd запускает ровно один процесс.
- Сборщик не меняет `/check`/`/orders`; это отдельный процесс и отдельная БД.

## Запуск на сервере

Короткая версия; полная — [docs/collector.md](../../docs/collector.md):

```bash
sudo install -m 600 deploy/collector.env.example /etc/tinvest-collector.env
sudoedit /etc/tinvest-collector.env   # SANDBOX_TOKEN + TINVEST_CA_BUNDLE
sudo install -m 644 deploy/tinvest-collector.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tinvest-collector
sudo journalctl -u tinvest-collector -f
```
