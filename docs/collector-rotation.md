# Ротация базы сборщика

**Статус:** актуален · **Дата:** 26.11.2026 · **Владелец:** @yato21, @Slaik563

Сервер сборщика держит только буфер: полная база перед ротацией выгружается на рабочую машину
([ADR-0013](decisions/0013-server-buffer.md)). Автоматизации нет — процедуру выполняет оператор
или агент по шагам ниже. **Удалять на сервере можно только после шага 5.**

## Чек-лист

```bash
# 1. процесс есть
pgrep -af "[t]ools.collector"

# 2. остановить и снять keepalive с cron, чтобы не поднялся в середине копирования
pkill -f "[t]ools.collector"
crontab -l > /tmp/cron.bak
crontab -l | grep -v keepalive.sh | crontab -

# 3. забрать файлы к себе
mkdir -p .backups/$(date +%F)
scp hostzcx@141.8.192.231:~/pretrade/orderbook.sqlite* .backups/$(date +%F)/

# 4. сверить sha256 (файл и wal) и проверить копию
sha256sum .backups/$(date +%F)/orderbook.sqlite*
python3 -c "import sqlite3,sys;c=sqlite3.connect(f'file:{sys.argv[1]}?mode=ro',uri=True);\
print(c.execute('pragma quick_check').fetchone());\
print(c.execute('select count(*), max(received_at) from snapshots').fetchone())" .backups/$(date +%F)/orderbook.sqlite

# 5. ТОЛЬКО ЕСЛИ ХЕШИ И ПРОВЕРКА СОШЛИСЬ: заменить базу на пустой шаблон
ssh hostzcx@141.8.192.231 'cd ~/pretrade && rm -f orderbook.sqlite*'
scp .backups/orderbook-empty.sqlite hostzcx@141.8.192.231:~/pretrade/orderbook.sqlite

# 6. вернуть cron и поднять сборщик
ssh hostzcx@141.8.192.231 'crontab /tmp/cron.bak && cd ~/pretrade && ./keepalive.sh'
# через минуту: процесс жив, база открывается, last_received_at свежий (в торговые часы)
```

## Шаблон пустой базы

`.backups/orderbook-empty.sqlite` — 36 КБ, `page_size=4096`, схема как у сборщика, `schema_version=1`.
Готовый шаблон нужен потому, что SQLite 3.7.17 на сервере создаёт новый файл с 1 КБ страницами,
а это вдвое больше объёма на тех же данных. Шаблон в git не хранится — он бинарный; если его нет,
создать копию рабочей базы и очистить:

```bash
python3 - <<'PY'
import sqlite3, shutil
shutil.copyfile(".backups/orderbook.sqlite", ".backups/orderbook-empty.sqlite")
c = sqlite3.connect(".backups/orderbook-empty.sqlite")
c.execute("DELETE FROM levels"); c.execute("DELETE FROM snapshots"); c.commit()
c.execute("VACUUM"); c.close()
PY
```

## Почему не автоматизируем

Выгрузка идёт на рабочую машину, которая не всегда включена; ошибка в автоматическом удалении
необратима. Поэтому гарантия — на операторе: шаг 5 не выполняется, пока не сошлись хеши и
`quick_check`. Защита от забывчивости — в C-010: сборщик останавливает запись на пороге размера
и пишет ошибку, а не упирается молча в квоту.