"""T-006: walk-the-book и экстраполяция остатка."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.execution.book import ExecutionError, extrapolated_impact, walk_the_book
from app.market.snapshot import Level, OrderBookView

MID = Decimal("300.10")


def make_book(bids: list[tuple[str, int]], asks: list[tuple[str, int]]) -> OrderBookView:
    bid_levels = tuple(Level(Decimal(price), Decimal(quantity)) for price, quantity in bids)
    ask_levels = tuple(Level(Decimal(price), Decimal(quantity)) for price, quantity in asks)
    return OrderBookView(
        bids=bid_levels,
        asks=ask_levels,
        best_bid=bid_levels[0].price,
        best_ask=ask_levels[0].price,
        mid=(bid_levels[0].price + ask_levels[0].price) / 2,
        spread_bps=Decimal(10000) * (ask_levels[0].price - bid_levels[0].price) / MID,
        limit_up=None,
        limit_down=None,
        orderbook_ts=datetime(2026, 11, 17, 9, 30, tzinfo=timezone.utc),
        price_currency="rub",
    )


def test_full_coverage_on_single_level() -> None:
    book = make_book([("300.05", 10)], [("300.15", 100)])

    result = walk_the_book(book, "buy", Decimal(50))

    assert result.vwap == Decimal("300.15")
    assert result.filled_lots == Decimal(50)
    assert result.coverage == 1
    assert result.worst_price == Decimal("300.15")
    assert result.estimated is False
    assert result.impact_extra_bps == 0
    assert result.impact_extra_range_bps is None
    assert float(result.slippage_bps) == pytest.approx(1.6661, abs=1e-4)


def test_walk_across_levels_gives_volume_weighted_price() -> None:
    book = make_book([("300.05", 10)], [("300.15", 10), ("300.20", 20)])

    result = walk_the_book(book, "buy", Decimal(30))

    assert result.filled_lots == Decimal(30)
    assert result.vwap == pytest.approx(Decimal("300.1833333"), abs=Decimal("1e-6"))
    assert result.coverage == 1
    assert result.worst_price == Decimal("300.20")
    assert float(result.slippage_bps) == pytest.approx(2.7768, abs=1e-3)


def test_quantity_exactly_at_level_boundary() -> None:
    book = make_book([("300.05", 10)], [("300.15", 10), ("300.20", 20)])

    result = walk_the_book(book, "buy", Decimal(10))

    assert result.vwap == Decimal("300.15")
    assert result.worst_price == Decimal("300.15")
    assert result.coverage == 1
    assert result.estimated is False


def test_partial_coverage_uses_power_law_and_range() -> None:
    book = make_book([("300.05", 10)], [("300.15", 10)])

    result = walk_the_book(book, "buy", Decimal(20), sigma_d=Decimal("0.02"), volume_d=Decimal(1000))

    assert result.filled_lots == Decimal(10)
    assert result.coverage == Decimal("0.5")
    assert result.estimated is True
    assert result.impact_extra_bps == Decimal("20")
    assert result.impact_extra_range_bps == (Decimal("10"), Decimal("30"))


def test_sell_side_is_mirrored_and_slippage_positive() -> None:
    book = make_book([("300.05", 10), ("300.00", 10)], [("300.15", 100)])

    result = walk_the_book(book, "sell", Decimal(15))

    assert result.worst_price == Decimal("300.00")
    assert result.vwap == pytest.approx(Decimal("300.0333333"), abs=Decimal("1e-6"))
    assert result.slippage_bps > 0
    assert float(result.slippage_bps) == pytest.approx(2.2219, abs=1e-3)


def test_sell_extrapolation_mirrors_buy() -> None:
    book = make_book([("300.05", 5)], [("300.15", 100)])

    result = walk_the_book(book, "sell", Decimal(15), sigma_d=Decimal("0.02"), volume_d=Decimal(1000))

    assert result.estimated is True
    assert result.impact_extra_bps == Decimal("20")
    assert result.slippage_bps > 0


def test_extrapolated_impact_formula() -> None:
    assert extrapolated_impact(Decimal(10), Decimal("0.02"), Decimal(1000)) == Decimal("20")
    assert extrapolated_impact(Decimal("0.25"), Decimal("0.05"), Decimal(100)) == Decimal(25)
    assert extrapolated_impact(Decimal(0), Decimal("0.02"), Decimal(1000)) == 0


def test_invalid_inputs_are_rejected() -> None:
    book = make_book([("300.05", 10)], [("300.15", 10)])

    with pytest.raises(ExecutionError, match="положительным"):
        walk_the_book(book, "buy", Decimal(0))
    with pytest.raises(ExecutionError, match="не хватает данных"):
        walk_the_book(book, "buy", Decimal(50))
    with pytest.raises(ExecutionError, match="некорректными"):
        extrapolated_impact(Decimal(1), Decimal("0.02"), Decimal(-1))


def test_degenerate_candles_are_not_an_error() -> None:
    """C-021: нет движения или объёма — остаток не оценён, а не отказ валидной заявке."""
    assert extrapolated_impact(Decimal(1), Decimal(0), Decimal(100)) == 0
    assert extrapolated_impact(Decimal(1), Decimal("0.02"), Decimal(0)) == 0

    book = make_book([("300.05", 10)], [("300.15", 10)])
    result = walk_the_book(book, "buy", Decimal(50), sigma_d=Decimal(0), volume_d=Decimal(1000))

    assert result.impact_extra_bps == 0
    assert result.impact_extra_range_bps is None, "нулевой удар — не «точно ноль»"
    assert result.estimated is True


def test_module_is_pure() -> None:
    source = Path("app/execution/book.py").read_text(encoding="utf-8")

    for forbidden in ("httpx", "import time", "random", "datetime.now"):
        assert forbidden not in source, f"в расчёте прохода появилось {forbidden}"


def test_buy_limit_below_ask_has_no_immediate_fill() -> None:
    book = make_book([("300.05", 10)], [("300.15", 100)])

    result = walk_the_book(book, "buy", Decimal(50), limit_price=Decimal("300.10"))

    assert result.filled_lots == 0
    assert result.coverage == 0
    assert result.vwap == Decimal("300.10")
    assert result.worst_price == Decimal("300.10")
    assert result.slippage_bps == 0
    assert result.impact_extra_bps == 0
    assert result.estimated is True


def test_buy_limit_caps_levels_and_keeps_remainder_unfilled() -> None:
    book = make_book([("300.05", 10)], [("300.15", 10), ("300.20", 20)])

    result = walk_the_book(book, "buy", Decimal(30), limit_price=Decimal("300.15"))

    assert result.filled_lots == Decimal(10)
    assert result.coverage == Decimal(10) / Decimal(30)
    assert result.vwap == Decimal("300.15")
    assert result.worst_price == Decimal("300.15")
    assert result.impact_extra_bps == 0
    assert result.estimated is True


def test_sell_limit_above_bid_has_no_immediate_fill_and_caps_levels() -> None:
    book = make_book([("300.05", 10), ("300.00", 10)], [("300.15", 100)])

    no_fill = walk_the_book(book, "sell", Decimal(5), limit_price=Decimal("300.10"))
    assert no_fill.filled_lots == 0
    assert no_fill.vwap == Decimal("300.10")

    partial = walk_the_book(book, "sell", Decimal(15), limit_price=Decimal("300.05"))
    assert partial.filled_lots == Decimal(10)
    assert partial.vwap == Decimal("300.05")
    assert partial.worst_price == Decimal("300.05")
    assert partial.estimated is True
