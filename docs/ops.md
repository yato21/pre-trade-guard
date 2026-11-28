# Окружение и эксплуатация

**Статус:** актуален · **Дата:** 26.11.2026 · **Владелец:** @yato21, @Slaik563

Как поднять проект, прогнать проверки и что делать с сервером. Секретов здесь нет: только имена переменных и пути.

## 1. Что нужно

Python 3.13, Node 24, `bun` для CLI GRACE, доступ к песочнице T-Invest. Сертификаты и токен в git не попадают: каждый собирает у себя.

## 2. Сертификаты

Домен `*.tbank.ru` подписан Russian Trusted Root CA (Минцифры). Без корневого сертификата клиент падает с `self signed certificate in certificate chain`.

```bash
mkdir -p certs
cp /etc/ssl/certs/ca-certificates.crt certs/ca-bundle.pem
# корень Минцифры: https://www.gosuslugi.ru/crt
# если пришёл в DER:
#   openssl x509 -inform DER -in russian_trusted_root_ca.cer -out ru-root.pem
cat ru-root.pem >> certs/ca-bundle.pem
```

Проверка: `curl --cacert certs/ca-bundle.pem -s -o /dev/null -w "%{http_code}\n" https://sandbox-invest-public-api.tbank.ru/mcp` — любой HTTP-код вместо ошибки TLS.

## 3. Токен

```bash
cp .env.example .env   # вписать SANDBOX_TOKEN
```

Токен показывается один раз, живёт три месяца с последнего использования, применить нужно в первые семь дней. Sandbox-токен отдельный: на обычных методах вернёт ошибку.

## 4. Локальный запуск

Зависимости закреплены в `backend/pyproject.toml`, полный набор версий включая транзитивные —
`backend/constraints.txt`:

```bash
python3 -m pip install -e 'backend[dev]' -c backend/constraints.txt
```

Пакет рассчитан на editable-установку из репозитория: `certs/` и `contract/` считаются от корня.
Для не-editable установки задайте `TINVEST_REPO_ROOT`.

```bash
# бэкенд
cd backend && python3 -m uvicorn app.main:app --port 8000

# фронт
cd frontend && npm ci && npm run dev
```

Фронт ходит относительными путями через прокси Vite. Адрес бэкенда задаётся в конфиге фронта, в коде не зашит.

## 5. Проверки

```bash
cd backend && python3 -m pytest -q
cd frontend && npx vitest run
grace lint --path .                         # GRACE 4
python3 scripts/check_no_advice.py          # запрет рекомендаций в текстах
```

Живой прогон:

```bash
python3 src/tinvest_mcp.py info --sandbox    # protocolVersion и сервер
python3 src/tinvest_mcp.py list --sandbox    # 68 инструментов
python3 src/tinvest_mcp.py call invest_get_orderbook '{"instrumentId":"SBER_TQBR","depth":10}' --sandbox
```

## 6. Сервер и сборщик

Сборщик работает отдельным процессом на сервере команды (`hostzcx@141.8.192.231`), каталог `~/pretrade`:
`backend/`, `tools/`, `certs/`, `.env`, `venv/`, `orderbook.sqlite`, `logs/`.

На сервере нет systemd (`systemctl` отсутствует, CentOS 7.9): запуск через `cron` и `keepalive.sh` — пульс каждые
пять минут, перезапуск, если лог не обновлялся больше 90 секунд. Проверено 24.11.2026: cron активен, сборщик
работал 4 дня, база 1,7 ГБ.

Скрипты в [deploy/](../deploy/): `run-collector.sh`, `keepalive.sh`, `collector.env.example`.
Ротация базы (выгрузка и замена на пустой шаблон) — [collector-rotation.md](collector-rotation.md).

```bash
cp deploy/run-collector.sh deploy/keepalive.sh ~/pretrade/
chmod +x ~/pretrade/run-collector.sh ~/pretrade/keepalive.sh
cp deploy/collector.env.example ~/pretrade/.env   # вписать SANDBOX_TOKEN

crontab -e
# */5 * * * * /home/<user>/pretrade/keepalive.sh >> /home/<user>/pretrade/logs/keepalive.log 2>&1
# @reboot     /home/<user>/pretrade/keepalive.sh >> /home/<user>/pretrade/logs/keepalive.log 2>&1

pgrep -af "[t]ools.collector"        # проверка, что процесс жив
```

Другой каталог установки — переменная `PRETRADE_DIR`.

## 7. Проверка записей

```bash
cd ~/pretrade && ./venv/bin/python - <<'PY'
import sqlite3, os
from datetime import datetime, timezone
c = sqlite3.connect("orderbook.sqlite")
now = datetime.now(timezone.utc)
for inst, n, t1 in c.execute("select instrument, count(*), max(received_at) from snapshots group by instrument order by instrument"):
    last = datetime.fromisoformat(t1.replace("Z", "+00:00"))
    print(f"{inst}: {n} снимков, последний {(now-last).total_seconds():.0f} с назад")
print("уровней:", c.execute("select count(*) from levels").fetchone()[0])
print("размер:", f"{os.path.getsize('orderbook.sqlite')/1048576:.0f} МБ")
PY
```

Ожидаемо: шаг около 5 секунд, последний снимок несколько секунд назад, дублей нет.

## 8. Типовые сбои

- `SANDBOX_TOKEN не задан` — `Settings.from_env(env_file=REPO_ROOT/".env")`; без явного `env_file` настройки не читаются.
- `self signed certificate` — не собран `certs/ca-bundle.pem`.
- `530 Access denied` при заливке по FTP — использовать SSH.
- `Bad owner or permissions on /etc/ssh/ssh_config.d/...` — `GIT_SSH_COMMAND='ssh -F /dev/null'`.
- `pgrep -af tools.collector` находит сам себя — искать по `"[t]ools.collector"`.

## Версия в пути и CORS

Все маршруты живут под `/v1`; прежние адреса без версии отвечают так же и помечены устаревшими
(они исчезнут по отдельному решению). Наш интерфейс ходит только на `/v1`.

CORS задаётся переменной окружения `CORS_ORIGINS` — список разрешённых origin через запятую.
Пустое значение означает, что CORS выключен: по умолчанию сервис чужие origin не разрешает.
Список читается при старте процесса:

```bash
CORS_ORIGINS=http://localhost:5173 uvicorn app.main:app
```

Сценарий для внешнего клиента: `docs/api/check-flow.md` и коллекция
`docs/api/t-invest-guard.postman_collection.json`. Текст флага в ответе необязателен: клиент может
строить свои формулировки по числам в `values`.

## Модель текста: смена настроек и деградация

Клиент модели создаётся один раз на процесс и переиспользуется, поэтому после смены провайдера,
модели или ключа в `.env` **бэкенд нужно перезапустить**: иначе он продолжит ходить старым клиентом.

Если модель отвечает пусто или её текст отклонён проверкой чисел, карточка показывает текст,
собранный без модели, и помечает это. Причину видно в ответе `/v1/check/narrative`:

| `reason` | Что значит |
| --- | --- |
| `disabled` | клиент модели не создан: нет `LLM_BASE_URL`, `LLM_MODEL` или `LLM_API_KEY` |
| `empty` | модель вернула пустой ответ (частый случай — «рассуждения» съели весь бюджет) |
| `numbers` | в тексте числа, которых нет ни в расчёте, ни в производных значениях |

Для провайдера DeepSeek рассуждения отключаются параметром `thinking`, а не `reasoning`; адаптер
подбирает параметр по адресу провайдера (ADR-0018).

## Журнал действий

Журнал ведётся в JSONL и только дописывается. Путь и границы задаются окружением:

| Переменная | Смысл |
| --- | --- |
| `JOURNAL_PATH` | файл журнала (по умолчанию `backend/artifacts/journal.jsonl`) |
| `JOURNAL_DISABLED` | `1` полностью выключает журнал |
| `JOURNAL_MAX_BYTES` | предел размера файла до перехода на новый |
| `JOURNAL_KEEP_FILES` | сколько старых файлов хранить |

Читать журнал человеку удобнее выгрузкой: `GET /v1/journal/export.csv` открывается таблицей в
русском Excel, `GET /v1/journal/summary` показывает сессии, долю изменивших решение и целостность
цепочки хешей. Целостность проверяется и из командной строки:

```bash
cd backend && python3 -c "from pathlib import Path; from app.journal.report import verify_file; print(verify_file(Path('artifacts/journal.jsonl')))"
```

Сессию задаёт клиент заголовком `X-Session-Id`; без заголовка событие получает собственную сессию.
В журнале нет ни токена, ни идентификатора счёта.
