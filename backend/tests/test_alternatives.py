"""T-008: альтернативное лимитное исполнение по сетке тиков."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.execution.alternatives import (
    DRIFT_SLOPE,
    MAX_GRID_K,
    WARNING_UPPER_BOUND,
    build_alternative,
    drift,
    expected_cost_bps,
    fill_probability,
    grid_prices,
)
from app.market.snapshot import Candle, Level, OrderBookView

BASE_TIME = datetime(2026, 11, 17, 9, 30, tzinfo=timezone.utc)


def make_book(bid: str = "300.05", ask: str = "300.15", limit_up: str | None = None, limit_down: str | None = None) -> OrderBookView:
    bid_price = Decimal(bid)
    ask_price = Decimal(ask)
    return OrderBookView(
        bids=(Level(bid_price, Decimal(1000)),),
        asks=(Level(ask_price, Decimal(1000)),),
        best_bid=bid_price,
        best_ask=ask_price,
        mid=(bid_price + ask_price) / 2,
        spread_bps=Decimal(10000) * (ask_price - bid_price) / ((bid_price + ask_price) / 2),
        limit_up=Decimal(limit_up) if limit_up else None,
        limit_down=Decimal(limit_down) if limit_down else None,
        orderbook_ts=BASE_TIME,
        price_currency="rub",
    )


def make_candles(count: int, low: str, high: str) -> list[Candle]:
    return [
        Candle(
            at=BASE_TIME + timedelta(minutes=index),
            open=Decimal(high),
            high=Decimal(high),
            low=Decimal(low),
            close=Decimal(low),
            volume=Decimal(100),
        )
        for index in range(count)
    ]


def test_drift_interpolates_and_extrapolates() -> None:
    assert drift(Decimal(0)) == Decimal("0.04")
    assert drift(Decimal(1)) == Decimal("0.46")
    assert drift(Decimal(2)) == pytest.approx(Decimal("0.995"), abs=Decimal("1e-9"))
    assert drift(Decimal(10)) == Decimal("4.21")
    assert drift(Decimal(12)) == Decimal("4.21") + 2 * DRIFT_SLOPE


def test_fill_probability_counts_windows() -> None:
    candles = make_candles(10, low="299.00", high="301.00")

    hit = fill_probability(candles, "buy", Decimal("299.50"), 5)
    miss = fill_probability(candles, "buy", Decimal("298.00"), 5)
    sell_hit = fill_probability(candles, "sell", Decimal("300.50"), 5)

    assert hit.windows == 2
    assert hit.probability == 1
    assert miss.probability == 0
    assert sell_hit.probability == 1


def test_fill_probability_without_candles_is_zero() -> None:
    estimate = fill_probability([], "buy", Decimal("300"), 5)

    assert estimate.windows == 0
    assert estimate.probability == 0


def test_grid_starts_at_best_price_and_respects_limits() -> None:
    book = make_book(limit_down="299.95")

    buy_prices = grid_prices(book, "buy", Decimal("0.01"))
    sell_prices = grid_prices(make_book(limit_up="300.25"), "sell", Decimal("0.01"))

    assert buy_prices[0] == Decimal("300.05")
    assert buy_prices[1] == Decimal("300.04")
    assert buy_prices[-1] == Decimal("299.95")
    assert len(buy_prices) == 11
    assert sell_prices[0] == Decimal("300.15")
    assert sell_prices[-1] == Decimal("300.25")
    assert MAX_GRID_K == 10


def test_expected_cost_uses_probability_and_drift() -> None:
    cost = expected_cost_bps(Decimal("0.5"), Decimal("300.05"), Decimal("300.10"), Decimal(0), "buy")

    assert cost == pytest.approx(Decimal("0.5") * (Decimal("-1.6661") + Decimal("0.04")), abs=Decimal("0.001"))


def test_alternative_is_deterministic() -> None:
    book = make_book()
    candles = make_candles(10, low="299.90", high="300.30")

    first = build_alternative(
        book, candles, side="buy", tick=Decimal("0.01"), horizon_minutes=5, as_is_slippage_bps=Decimal("4.67")
    )
    second = build_alternative(
        book, candles, side="buy", tick=Decimal("0.01"), horizon_minutes=5, as_is_slippage_bps=Decimal("4.67")
    )

    assert first == second
    assert first is not None
    assert first.estimated is True
    assert first.horizon_minutes == 5
    assert first.grid_size == 11
    assert first.expected_fill_probability >= 0
    assert first.delta_vs_as_is_bps == Decimal("4.67") - first.expected_cost_bps


def test_closed_market_or_no_candles_returns_none() -> None:
    book = make_book()

    assert build_alternative(book, [], side="buy", tick=Decimal("0.01"), horizon_minutes=5, as_is_slippage_bps=Decimal(1)) is None
    assert (
        build_alternative(
            book, [], side="sell", tick=Decimal("0.01"), horizon_minutes=5, as_is_slippage_bps=Decimal(1)
        )
        is None
    )


def test_warning_text_is_stable() -> None:
    assert "верхняя граница" in WARNING_UPPER_BOUND
