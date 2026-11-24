# deploy/

**Статус:** актуален · **Дата:** 24.11.2026 · **Владелец:** @Slaik563

Запуск сборщика стакана на сервере команды. Проверено на сервере 24.11.2026: CentOS 7.9 без systemd,
`cron` и сторож, база `orderbook.sqlite` рядом с проектом.

| Файл | Что делает |
| --- | --- |
| `run-collector.sh` | поднимает `python -m tools.collector`, все параметры через env с дефолтами |
| `keepalive.sh` | пульс из cron: перезапуск, если процесса нет или лог не обновлялся 90 с; ротация логов после 50 МБ |
| `collector.env.example` | переменные окружения сборщика; секрет вписывается на сервере |

## Установка

```bash
# каталог установки по умолчанию ~/pretrade
cp deploy/run-collector.sh deploy/keepalive.sh ~/pretrade/
chmod +x ~/pretrade/run-collector.sh ~/pretrade/keepalive.sh
cp deploy/collector.env.example ~/pretrade/.env   # вписать SANDBOX_TOKEN

crontab -e
# */5 * * * * /home/<user>/pretrade/keepalive.sh >> /home/<user>/pretrade/logs/keepalive.log 2>&1
# @reboot     /home/<user>/pretrade/keepalive.sh >> /home/<user>/pretrade/logs/keepalive.log 2>&1
```

Другой каталог — задать `PRETRADE_DIR`. Подробности эксплуатации — [../docs/ops.md](../docs/ops.md).

## Чего здесь нет

Исторический план systemd (`tinvest-collector.service`, env с путями `/etc` и `/var/lib`) перенесён в
[docs/archive/](../docs/archive/): на сервере systemd нет, применять его нельзя. На те файлы ссылаются
доказательства C-004 и C-005.
