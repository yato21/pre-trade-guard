#!/bin/bash
# Сторож сборщика: поднимает процесс, если он мёртв или завис.
set -uo pipefail

PRETRADE_DIR="${PRETRADE_DIR:-$HOME/pretrade}"
cd "$PRETRADE_DIR"
mkdir -p logs

LOG_LIMIT_BYTES="${LOG_LIMIT_BYTES:-52428800}"
STALE_SECONDS="${STALE_SECONDS:-90}"

for f in logs/collector.log logs/keepalive.log; do
  if [ -f "$f" ] && [ "$(stat -c %s "$f")" -gt "$LOG_LIMIT_BYTES" ]; then
    mv "$f" "$f.1"
  fi
done

log_age() {
  [ -f logs/collector.log ] || { echo 99999; return; }
  echo $(( $(date +%s) - $(stat -c %Y logs/collector.log) ))
}

start() {
  setsid nohup "$PRETRADE_DIR/run-collector.sh" >/dev/null 2>&1 < /dev/null &
  sleep 2
  echo "$(date -Is) started pid=$(pgrep -f '[t]ools.collector' | head -1 || true)"
}

age=$(log_age)
pid=$(pgrep -f "[t]ools.collector" | head -1 || true)

if [ -z "$pid" ]; then
  start
elif [ "$age" -gt "$STALE_SECONDS" ]; then
  echo "$(date -Is) watchdog: лог не обновлялся ${age}с, pid=$pid — перезапуск"
  pkill -f "[t]ools.collector"
  sleep 2
  start
else
  echo "$(date -Is) ok pid=$pid log_age=${age}s"
fi
