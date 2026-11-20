import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.collector.service import CollectorConfig, OrderBookCollector
from tools.collector.store import OrderBookStore


def _raw(ts: str = "2026-11-17T12:00:00Z", bid: str = "87.75", ask: str = "87.80") -> dict:
    return {
        "bids": [{"price": {"units": bid.split(".")[0], "nano": int(bid.split(".")[1]) * 1_000_000}, "quantity": "10"}],
        "asks": [{"price": {"units": ask.split(".")[0], "nano": int(ask.split(".")[1]) * 1_000_000}, "quantity": "15"}],
        "limitUp": {"units": "98", "nano": 200_000_000},
        "limitDown": {"units": "76", "nano": 350_000_000},
        "orderbookTs": ts,
    }


class FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    async def call_tool(self, name, arguments, ttl_seconds=None):
        self.calls.append((name, dict(arguments), ttl_seconds))
        value = self.responses.get(arguments["instrumentId"])
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise RuntimeError("нет ответа")
        return SimpleNamespace(data=value)


def _collector(tmp_path, responses, instruments=("RNFT_TQBR",)):
    config = CollectorConfig(
        instruments=instruments,
        interval_seconds=0.01,
        depth=50,
        db_path=tmp_path / "book.sqlite3",
    )
    store = OrderBookStore(config.db_path)
    clock = lambda: datetime(2026, 11, 17, 12, 0, 1, tzinfo=timezone.utc)
    collector = OrderBookCollector(client=FakeClient(responses), store=store, config=config, clock=clock)
    return collector, store


async def test_poll_once_records_book_and_uses_fresh_response(tmp_path):
    collector, store = _collector(tmp_path, {"RNFT_TQBR": _raw()})
    result = await collector.poll_once()
    assert result.recorded == 1
    assert result.duplicates == 0
    assert result.errors == 0
    assert store.count_snapshots() == 1
    assert store.count_levels() == 2
    assert collector.client.calls[0][0] == "invest_get_orderbook"
    assert collector.client.calls[0][1] == {"instrumentId": "RNFT_TQBR", "depth": 50}
    assert collector.client.calls[0][2] == 0
    store.close()


async def test_poll_once_deduplicates_same_exchange_timestamp(tmp_path):
    collector, store = _collector(tmp_path, {"RNFT_TQBR": _raw()})
    assert (await collector.poll_once()).recorded == 1
    assert (await collector.poll_once()).duplicates == 1
    assert store.count_snapshots() == 1
    assert store.count_levels() == 2
    store.close()


async def test_one_bad_instrument_does_not_stop_others(tmp_path):
    collector, store = _collector(
        tmp_path,
        {"RNFT_TQBR": RuntimeError("boom"), "SBER_TQBR": _raw(bid="300.10", ask="300.20")},
        instruments=("RNFT_TQBR", "SBER_TQBR"),
    )
    result = await collector.poll_once()
    assert result.recorded == 1
    assert result.errors == 1
    assert store.count_snapshots() == 1
    store.close()


async def test_market_error_is_logged_not_raised(tmp_path):
    collector, store = _collector(tmp_path, {"RNFT_TQBR": {"bids": [], "asks": [], "orderbookTs": "2026-11-17T12:00:00Z"}})
    result = await collector.poll_once()
    assert result.recorded == 0
    assert result.errors == 1
    assert store.count_snapshots() == 0
    store.close()


async def test_run_waits_between_cycles_and_stops(tmp_path):
    collector, store = _collector(tmp_path, {"RNFT_TQBR": _raw()})
    stop = asyncio.Event()
    task = asyncio.create_task(collector.run(stop))
    await asyncio.sleep(0.035)
    stop.set()
    await asyncio.wait_for(task, timeout=1)
    assert len(collector.client.calls) >= 2
    assert store.count_snapshots() == 1
    store.close()


def test_config_rejects_invalid_interval_and_instruments():
    with pytest.raises(ValueError):
        CollectorConfig.from_env(env={"COLLECTOR_INTERVAL_SECONDS": "0"})
    with pytest.raises(ValueError):
        CollectorConfig.from_env(env={"COLLECTOR_INSTRUMENTS": "RNFT"})
    with pytest.raises(ValueError):
        CollectorConfig.from_env(env={"COLLECTOR_DEPTH": "51"})


def test_config_reads_custom_values(tmp_path):
    config = CollectorConfig.from_env(
        env={
            "COLLECTOR_INSTRUMENTS": "sber_tqbr, GAZP_TQBR",
            "COLLECTOR_INTERVAL_SECONDS": "2.5",
            "COLLECTOR_DEPTH": "10",
            "COLLECTOR_DB_PATH": str(tmp_path / "x.sqlite3"),
        }
    )
    assert config.instruments == ("SBER_TQBR", "GAZP_TQBR")
    assert config.interval_seconds == 2.5
    assert config.depth == 10
    assert config.db_path == Path(tmp_path / "x.sqlite3")
