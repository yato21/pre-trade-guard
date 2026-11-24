# Сборщик стакана на сервере

`C-004-COLLECTOR` — отдельный процесс, который опрашивает `invest_get_orderbook` и пишет снимки
в SQLite. Он не входит в FastAPI, не влияет на `/check` и не требует LLM. API-контракт не меняется.
Код лежит в `tools/collector` как вспомогательный инструмент для датасета модели, а не как часть
приложения: API его не импортирует, и после обучения модели папку можно удалить без последствий
для `/check`. Общий разбор стакана и MCP-клиент берутся из `backend/app`.

## Что хранится

- `snapshots`: инструмент, `exchange_ts` из ответа MCP, `received_at`, лучшие bid/ask,
  `limitUp/limitDown`, исходный `raw_json`.
- `levels`: уровни bid/ask с ценой и количеством в виде Decimal-строк.
- Повтор с тем же инструментом и `exchange_ts` игнорируется: закрытая сессия не раздувает базу.
- SQLite работает в WAL; снимок и уровни пишутся одной транзакцией.

Инструменты по умолчанию: `RNFT_TQBR`, `SBER_TQBR`, `GAZP_TQBR`. Интервал по умолчанию 5 секунд,
глубина 50. Для трёх бумаг это около 36 запросов в минуту — с большим запасом к лимиту T-Invest.

## Установка на Linux-сервере

Нужны Python 3.13, venv, git/rsync и системный пользователь `tinvest`. Пример для `/opt/tinvest`:

```bash
sudo useradd --system --home /opt/tinvest --shell /usr/sbin/nologin tinvest
sudo mkdir -p /opt/tinvest /var/lib/tinvest-collector
sudo chown -R tinvest:tinvest /opt/tinvest /var/lib/tinvest-collector

# Разместите репозиторий в /opt/tinvest (rsync/git clone), затем:
sudo -u tinvest python3.13 -m venv /opt/tinvest/.venv
sudo -u tinvest /opt/tinvest/.venv/bin/pip install -e /opt/tinvest

# Сертификаты MCP: положите ca-bundle.pem туда, куда указывает TINVEST_CA_BUNDLE.
sudo install -d -o tinvest -g tinvest /opt/tinvest/certs
sudo install -m 644 ca-bundle.pem /opt/tinvest/certs/ca-bundle.pem

# Секреты и настройки: файл читает только root, процесс получает переменные через systemd.
sudo install -m 600 deploy/collector.env.example /etc/tinvest-collector.env
sudoedit /etc/tinvest-collector.env
# Впишите SANDBOX_TOKEN и при необходимости TINVEST_CA_BUNDLE=/opt/tinvest/certs/ca-bundle.pem

sudo install -m 644 deploy/tinvest-collector.service /etc/systemd/system/tinvest-collector.service
sudo systemctl daemon-reload
sudo systemctl enable --now tinvest-collector
```

Unit запускает `python -m tools.collector`, пишет в `/var/lib/tinvest-collector` и перезапускается
при падении. В самом unit нет токена: только `EnvironmentFile=/etc/tinvest-collector.env`.

## Проверка

Сначала один проход без постоянного цикла:

```bash
sudo systemctl stop tinvest-collector
sudo systemd-run --wait --collect --unit=tinvest-collector-once \
  --uid=tinvest --gid=tinvest \
  --property=EnvironmentFile=/etc/tinvest-collector.env \
  --property=WorkingDirectory=/opt/tinvest \
  /opt/tinvest/.venv/bin/python -m tools.collector --once
sudo journalctl -u tinvest-collector-once -b --no-pager
```

`systemd-run` читает `EnvironmentFile` от root и запускает процесс уже от `tinvest`; в командной
строке токена нет. Успешный проход завершается кодом 0 и пишет `collector_once` в JSON-лог.
Затем:

```bash
sudo systemctl start tinvest-collector
sudo systemctl status tinvest-collector
sudo journalctl -u tinvest-collector -f

sqlite3 /var/lib/tinvest-collector/orderbook.sqlite3 \
  "select instrument, count(*) from snapshots group by instrument;"
sqlite3 /var/lib/tinvest-collector/orderbook.sqlite3 \
  "select instrument, exchange_ts, received_at, best_bid, best_ask from snapshots order by id desc limit 5;"
```

Остановка и отключение автозапуска:

```bash
sudo systemctl stop tinvest-collector
sudo systemctl disable tinvest-collector
```

## Настройки

| Переменная | По умолчанию | Смысл |
|---|---|---|
| `COLLECTOR_INSTRUMENTS` | `RNFT_TQBR,SBER_TQBR,GAZP_TQBR` | список `TICKER_CLASSCODE` через запятую |
| `COLLECTOR_INTERVAL_SECONDS` | `5` | пауза после полного прохода |
| `COLLECTOR_DEPTH` | `50` | глубина стакана 1..50 |
| `COLLECTOR_DB_PATH` | `var/orderbook.sqlite` | путь SQLite; на сервере — `/var/lib/...` |
| `TINVEST_CA_BUNDLE` | встроенный путь репозитория | бандл сертификатов |
| `SANDBOX_TOKEN` | — | обязательный секрет, только в env-файле |

Путь БД должен совпадать с `StateDirectory`/`ReadWritePaths` в unit. Если меняете путь, меняйте
и unit, иначе `ProtectSystem=strict` не даст писать.

## Ограничения и эксплуатация

- T-Invest не отдаёт исторические стаканы: данные до первого запуска не восстановить.
- Сборщик не различает торговые сессии и праздники: он опрашивает постоянно, а одинаковый
  `exchange_ts` отбрасывается. Это осознанно: не пропустить внеурочную сессию важнее, чем сэкономить
  несколько запросов.
- Ретеншн пока не автоматизирован. Следите за размером БД; `raw_json` — самая объёмная колонка.
- Не запускайте два экземпляра на одну БД: SQLite выдержит, но получите лишние запросы и гонку
  одинаковых снимков. systemd держит один процесс.
- Резервная копия: `sqlite3 /var/lib/tinvest-collector/orderbook.sqlite3 ".backup '/tmp/orderbook.bak'"`.
- После обновления кода: остановить unit, обновить `/opt/tinvest`, `pip install -e backend`,
  запустить снова. Схема создаётся идемпотентно.
