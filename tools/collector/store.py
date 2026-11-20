# START_MODULE_CONTRACT
#   PURPOSE: Хранить снимки стакана и уровни в SQLite для последующего анализа и replay.
#   SCOPE: Схема snapshots/levels, WAL, транзакционная запись, дедупликация по instrument+exchange_ts.
#           Опрос MCP и расписание — в M-ORDERBOOK-COLLECTOR.
#   DEPENDS: none
#   LINKS: M-ORDERBOOK-STORE, V-M-ORDERBOOK-STORE
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   OrderBookStore - SQLite-хранилище снимков и уровней
#   OrderBookStore.write_snapshot - записать снимок и уровни одной транзакцией
#   OrderBookStore.count_snapshots - число снимков
#   OrderBookStore.count_levels - число уровней
#   OrderBookStore.last_received_at - время последней записи
#   OrderBookStore.close - checkpoint WAL и закрыть соединение
#   SCHEMA_VERSION - версия схемы SQLite
# END_MODULE_MAP
"""SQLite-хранилище стакана.

Один писатель, append-only. Снимок и его уровни пишутся одной транзакцией: половина стакана
в базе не остаётся. Повтор с тем же instrument+exchange_ts отбрасывается, чтобы непрерывный
опрос закрытой сессии не раздувал файл.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from app.market.snapshot import OrderBookView

SCHEMA_VERSION = 1


def _as_text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _as_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class OrderBookStore:
    """Тонкая обёртка над sqlite3; никаких сетевых вызовов и глобального состояния."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(Path(path).expanduser())
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA foreign_keys=ON")
        self._connection.execute("PRAGMA busy_timeout=5000")
        self._initialize()

    def _initialize(self) -> None:
        with self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instrument TEXT NOT NULL,
                    exchange_ts TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    best_bid TEXT NOT NULL,
                    best_ask TEXT NOT NULL,
                    limit_up TEXT,
                    limit_down TEXT,
                    raw_json TEXT NOT NULL,
                    UNIQUE(instrument, exchange_ts)
                );
                CREATE TABLE IF NOT EXISTS levels (
                    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
                    side TEXT NOT NULL CHECK (side IN ('bid', 'ask')),
                    price TEXT NOT NULL,
                    quantity TEXT NOT NULL,
                    PRIMARY KEY (snapshot_id, side, price)
                );
                CREATE INDEX IF NOT EXISTS idx_snapshots_instrument_ts
                    ON snapshots(instrument, exchange_ts);
                CREATE INDEX IF NOT EXISTS idx_levels_snapshot
                    ON levels(snapshot_id, side, price);
                """
            )
            row = self._connection.execute("SELECT version FROM schema_version LIMIT 1").fetchone()
            if row is None:
                self._connection.execute("INSERT INTO schema_version(version) VALUES (?)", (SCHEMA_VERSION,))

    def write_snapshot(
        self,
        instrument: str,
        book: OrderBookView,
        received_at: datetime,
        raw: Mapping[str, Any],
    ) -> bool:
        """Записать снимок. False означает, что такой exchange_ts уже был."""
        exchange_ts = _as_utc(book.orderbook_ts)
        raw_json = json.dumps(raw, ensure_ascii=False, separators=(",", ":"), default=str)
        with self._connection:
            cursor = self._connection.execute(
                """
                INSERT OR IGNORE INTO snapshots
                    (instrument, exchange_ts, received_at, best_bid, best_ask, limit_up, limit_down, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    instrument,
                    exchange_ts,
                    _as_utc(received_at),
                    str(book.best_bid),
                    str(book.best_ask),
                    _as_text(book.limit_up),
                    _as_text(book.limit_down),
                    raw_json,
                ),
            )
            if cursor.rowcount == 0:
                return False
            snapshot_id = int(cursor.lastrowid)
            rows = [
                (snapshot_id, "bid", str(level.price), str(level.quantity))
                for level in book.bids
            ] + [
                (snapshot_id, "ask", str(level.price), str(level.quantity))
                for level in book.asks
            ]
            self._connection.executemany(
                "INSERT OR REPLACE INTO levels(snapshot_id, side, price, quantity) VALUES (?, ?, ?, ?)",
                rows,
            )
        return True

    def count_snapshots(self) -> int:
        row = self._connection.execute("SELECT COUNT(*) AS n FROM snapshots").fetchone()
        return int(row["n"])

    def count_levels(self) -> int:
        row = self._connection.execute("SELECT COUNT(*) AS n FROM levels").fetchone()
        return int(row["n"])

    def last_received_at(self) -> str | None:
        row = self._connection.execute("SELECT received_at FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
        return None if row is None else str(row["received_at"])

    def close(self) -> None:
        self._connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self._connection.close()
