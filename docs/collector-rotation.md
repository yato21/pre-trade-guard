# Ротация базы сборщика

**Статус:** актуален · **Дата:** 26.11.2026 · **Владелец:** @yato21, @Slaik563

Сервер сборщика держит только буфер: полная база перед ротацией выгружается на рабочую машину
([ADR-0013](decisions/0013-server-buffer.md)). Автоматизации нет — процедуру выполняет оператор
или агент по шагам ниже. **Удалять на сервере можно только после шага 4.**

## Чек-лист

```bash
SSH='ssh hostzcx@141.8.192.231'
ARCHIVE=".backups/$(date +%F)"

# 1. процесс есть — на сервере
$SSH 'pgrep -af "[t]ools.collector"'

# 2. остановить сборщик и снять keepalive с cron — тоже на сервере,
#    иначе процесс продолжит писать, пока шаг 3 копирует, и шаг 5 удалит базу под ним
$SSH 'pkill -f "[t]ools.collector"; crontab -l > /tmp/cron.bak; crontab -l | grep -v keepalive.sh | crontab -'

# 3. забрать файлы к себе
mkdir -p "$ARCHIVE"
scp hostzcx@141.8.192.231:~/pretrade/orderbook.sqlite* "$ARCHIVE"/

# 4. сверить sha256 и проверить копию
sha256sum "$ARCHIVE"/orderbook.sqlite*
python3 - "$ARCHIVE/orderbook.sqlite" <<'PY'
import sqlite3, sys
c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
print("quick_check:", c.execute("PRAGMA quick_check").fetchone()[0])
print("снимков, последний:", c.execute("select count(*), max(received_at) from snapshots").fetchone())
PY

# 5. ТОЛЬКО ЕСЛИ ШАГ 4 СОШЁЛСЯ: удалить на сервере и поставить пустой шаблон
$SSH 'cd ~/pretrade && rm -f orderbook.sqlite orderbook.sqlite-wal orderbook.sqlite-shm'
scp .backups/orderbook-empty.sqlite hostzcx@141.8.192.231:~/pretrade/orderbook.sqlite

# 6. вернуть cron и поднять сборщик
$SSH 'crontab /tmp/cron.bak && cd ~/pretrade && ./keepalive.sh'
# через минуту: процесс жив, база открывается; last_received_at свежий только в торговые часы
```

## Шаблон пустой базы

`.backups/orderbook-empty.sqlite` — 36 КБ, `page_size=4096`, схема как у сборщика, `schema_version=1`.
Готовый шаблон нужен потому, что SQLite 3.7.17 на сервере создаёт новый файл с 1 КБ страницами,
а это вдвое больше объёма на тех же данных. В git шаблон не хранится — он бинарный; если его нет,
собрать из свежего архива (`ARCHIVE` — как в шаге 3):

```bash
python3 - "$ARCHIVE/orderbook.sqlite" <<'PY'
import sqlite3, shutil, sys
shutil.copyfile(sys.argv[1], ".backups/orderbook-empty.sqlite")
c = sqlite3.connect(".backups/orderbook-empty.sqlite")
c.execute("DELETE FROM levels")
c.execute("DELETE FROM snapshots")
c.commit()
c.execute("VACUUM")
c.close()
PY
```

## Что сохраняется

Выгружается и хранится **вся база, включая `raw_json`** — это исходный ответ биржи
(`bids`, `asks`, `limitUp`, `limitDown`, `orderbookTs`, `priceCurrency`). Колонки `best_bid`,
`best_ask`, `levels` — наша интерпретация; без `raw_json` её нельзя перепроверить, если поменяется
парсер или найдётся ошибка разбора. Поэтому `raw_json` не обнуляется ни на сервере, ни в архиве:
буфер на несколько дней стоит около 0,4 ГБ, а архив живёт на рабочей машине.

## Почему не автоматизируем

Выгрузка идёт на рабочую машину, которая не всегда включена; ошибка в автоматическом удалении
необратима. Поэтому гарантия — на операторе: шаг 5 не выполняется, пока не сошлись хеши и
`quick_check`. Защита от забывчивости появится в C-010: сборщик **должен** останавливать запись
на пороге размера и писать ошибку, а не упираться молча в квоту.
