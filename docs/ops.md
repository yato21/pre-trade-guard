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
cd backend && python3 -m pytest -q && cd ../frontend && npx vitest run
grace lint --path . && python3 scripts/check_no_advice.py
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

Свежесть снимков сборщика проверяется тем же скриптом, что и раньше: шаг около 5 секунд, последний
снимок несколько секунд назад, дублей нет.

## 8. Типовые сбои

- `SANDBOX_TOKEN не задан` — `Settings.from_env(env_file=REPO_ROOT/".env")`; без явного `env_file` настройки не читаются.
- `self signed certificate` — не собран `certs/ca-bundle.pem`.
- `530 Access denied` при заливке по FTP — использовать SSH.
- `Bad owner or permissions on /etc/ssh/ssh_config.d/...` — `GIT_SSH_COMMAND='ssh -F /dev/null'`.
- `pgrep -af tools.collector` находит сам себя — искать по `"[t]ools.collector"`.

## Версия в пути, CORS и модель текста

Все маршруты живут под `/v1`; прежние адреса отвечают так же и помечены устаревшими (удаление —
отдельное решение). CORS задаётся `CORS_ORIGINS` (origin через запятую, пустое значение означает
«выключен») и читается при старте: `CORS_ORIGINS=http://localhost:5173 uvicorn app.main:app`.
Сценарий для внешнего клиента — `docs/api/check-flow.md`; текст флага в ответе необязателен.

Клиент модели создаётся один раз на процесс, поэтому после смены провайдера или ключа бэкенд
**нужно перезапустить**. Причина текста без модели видна в `/v1/check/narrative`, поле `reason`:
`disabled` (клиента нет), `empty` (модель ответила пусто — часто «рассуждения» съели бюджет),
`numbers` (в тексте числа вне данных). У DeepSeek рассуждения отключаются параметром `thinking`,
а не `reasoning` — параметр подбирается по адресу провайдера (ADR-0018).

## Настройки проверки

**Бюджеты проверки.** Общий бюджет `/v1/check` — 8 с: он охватывает профиль, статику и сбор снимков.
Профиль счёта ограничен 3 с отдельно: не успел — ответом приходит отказ `MCP_TIMEOUT`
(504, «квалификация не проверена»), потому что показывать расчёт по квалификационному инструменту при
неизвестном статусе клиента нельзя (ADR-0026). Статика инструмента в бюджет не деградирует: без лота и
тика карточку не собрать, поэтому медленный ответ даёт таймаут. Значения заданы константами сервиса
проверки (`DEFAULT_TOTAL_TIMEOUT_SECONDS`, `DEFAULT_PREPARE_TIMEOUT_SECONDS`), а не переменными
окружения (ADR-0025).

Пороги проверки читаются из окружения с префиксом `CHECKS_`. Предел справочных вызовов
`CHECKS_SECTOR_LOOKUP_LIMIT` (по три вызова на бумажную позицию) задаёт, у скольких позиций
считается сектор: сверх него доля сектора не считается, и карточка предупреждает об этом. По
умолчанию 12 вызовов — четыре бумажные позиции.

## Журнал действий

Журнал только дописывается; настройки в окружении: `JOURNAL_PATH` (по умолчанию
`backend/artifacts/journal.jsonl`), `JOURNAL_DISABLED`, `JOURNAL_MAX_BYTES`, `JOURNAL_KEEP_FILES`,
`JOURNAL_EXPORT_ENABLED`. **Выгрузка и сводка выключены по умолчанию**: они отдают историю действий.

Запись защищена блокировкой файла (`flock`, Linux), состояние сверяется с якорем и хвостом,
поэтому два процесса не разорвут цепочку; один писатель всё равно рекомендуется, а вне Linux
гарантия не действует (ADR-0023). Сессию задаёт
клиент заголовком `X-Session-Id`; в журнале нет ни токена, ни идентификатора счёта, зато есть
инстанс — хост и номер процесса. Целостность:

```bash
cd backend && python3 -c "from pathlib import Path; from app.journal.report import verify_file; print(verify_file(Path('artifacts/journal.jsonl')))"
```
