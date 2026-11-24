#!/bin/bash
# Запуск сборщика стакана. Каталог установки по умолчанию — ~/pretrade.
set -euo pipefail

PRETRADE_DIR="${PRETRADE_DIR:-$HOME/pretrade}"
cd "$PRETRADE_DIR"

export COLLECTOR_DB_PATH="${COLLECTOR_DB_PATH:-$PRETRADE_DIR/orderbook.sqlite}"
export COLLECTOR_INSTRUMENTS="${COLLECTOR_INSTRUMENTS:-RNFT_TQBR,SBER_TQBR,GAZP_TQBR}"
export COLLECTOR_INTERVAL_SECONDS="${COLLECTOR_INTERVAL_SECONDS:-5}"
export COLLECTOR_DEPTH="${COLLECTOR_DEPTH:-50}"

mkdir -p logs
exec ./venv/bin/python -m tools.collector >> logs/collector.log 2>&1
