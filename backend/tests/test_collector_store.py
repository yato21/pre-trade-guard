from datetime import datetime, timezone
from decimal import Decimal

from tools.collector.store import OrderBookStore
from app.market.snapshot import Level, OrderBookView


def _book(ts: datetime | None = None) -> OrderBookView:
    moment = ts or datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
    return OrderBookView(
        bids=(Level(Decimal("87.75"), Decimal("10")), Level(Decimal("87.70"), Decimal("20"))),
        asks=(Level(Decimal("87.80"), Decimal("15")), Level(Decimal("87.85"), Decimal("25"))),
        best_bid=Decimal("87.75"),
        best_ask=Decimal("87.80"),
        mid=Decimal("87.775"),
        spread_bps=Decimal("5.698"),
        limit_up=Decimal("98.2"),
        limit_down=Decimal("76.35"),
        orderbook_ts=moment,
        price_currency="rub",
    )


def test_store_writes_snapshot_levels_and_deduplicates(tmp_path):
    store = OrderBookStore(tmp_path / "orderbook.sqlite3")
    raw = {"bids": [{"price": "87.75"}], "asks": [{"price": "87.80"}]}
    assert store.write_snapshot("RNFT_TQBR", _book(), datetime(2026, 11, 17, 12, 0, 1, tzinfo=timezone.utc), raw)
    assert store.count_snapshots() == 1
    assert store.count_levels() == 4
    assert store.last_received_at() == "2026-11-17T12:00:01Z"

    assert not store.write_snapshot(
        "RNFT_TQBR",
        _book(),
        datetime(2026, 11, 17, 12, 0, 2, tzinfo=timezone.utc),
        raw,
    )
    assert store.count_snapshots() == 1
    assert store.count_levels() == 4
    store.close()


def test_store_is_append_only_by_exchange_timestamp(tmp_path):
    store = OrderBookStore(tmp_path / "orderbook.sqlite3")
    first = _book(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc))
    second = _book(datetime(2026, 11, 17, 12, 0, 5, tzinfo=timezone.utc))
    assert store.write_snapshot("SBER_TQBR", first, datetime.now(timezone.utc), {})
    assert store.write_snapshot("SBER_TQBR", second, datetime.now(timezone.utc), {})
    assert store.count_snapshots() == 2
    store.close()
