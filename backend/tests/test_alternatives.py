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
    depth_facts,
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
        book, candles, side="buy", tick=Decimal("0.01"), horizon_minutes=5,
        as_is_total_bps=Decimal("5.12"), fees_bps=Decimal("0.45"), as_is_filled_lots=Decimal(10),
    )
    second = build_alternative(
        book, candles, side="buy", tick=Decimal("0.01"), horizon_minutes=5,
        as_is_total_bps=Decimal("5.12"), fees_bps=Decimal("0.45"), as_is_filled_lots=Decimal(10),
    )

    assert first == second
    assert first is not None
    assert first.estimated is True
    assert first.horizon_minutes == 5
    assert first.grid_size == 11
    assert first.expected_fill_probability >= 0
    assert first.delta_vs_as_is_bps == first.expected_cost_bps + Decimal("0.45") - Decimal("5.12")


def test_unexecuted_order_is_not_compared_with_alternative() -> None:
    """Нулевое исполнение: сравнения нет, но сама альтернатива остаётся."""
    book = make_book()
    candles = make_candles(10, low="299.90", high="300.30")

    executed = build_alternative(
        book, candles, side="buy", tick=Decimal("0.01"), horizon_minutes=5,
        as_is_total_bps=Decimal("5.12"), fees_bps=Decimal("0.45"), as_is_filled_lots=Decimal(10),
    )
    unexecuted = build_alternative(
        book, candles, side="buy", tick=Decimal("0.01"), horizon_minutes=5,
        as_is_total_bps=Decimal("0"), fees_bps=Decimal("0.45"), as_is_filled_lots=Decimal(0),
    )

    assert executed is not None and executed.delta_vs_as_is_bps is not None
    assert unexecuted is not None and unexecuted.delta_vs_as_is_bps is None
    assert unexecuted.price == executed.price
    assert unexecuted.queue_ahead_lots == executed.queue_ahead_lots


def test_closed_market_or_no_candles_returns_none() -> None:
    book = make_book()

    assert (
        build_alternative(
            book, [], side="buy", tick=Decimal("0.01"), horizon_minutes=5,
            as_is_total_bps=Decimal(1), as_is_filled_lots=Decimal(10),
        )
        is None
    )
    assert (
        build_alternative(
            book, [], side="sell", tick=Decimal("0.01"), horizon_minutes=5,
            as_is_total_bps=Decimal(1), as_is_filled_lots=Decimal(10),
        )
        is None
    )


def test_warning_text_is_stable() -> None:
    assert "верхняя граница" in WARNING_UPPER_BOUND


def make_book_with_levels(bids: list[tuple[str, str]], asks: list[tuple[str, str]]) -> OrderBookView:
    """Стакан с несколькими уровнями: нужен для проверки очереди и объёма на пути."""
    bid_levels = tuple(Level(Decimal(price), Decimal(qty)) for price, qty in bids)
    ask_levels = tuple(Level(Decimal(price), Decimal(qty)) for price, qty in asks)
    best_bid = bid_levels[0].price
    best_ask = ask_levels[0].price
    return OrderBookView(
        bids=bid_levels,
        asks=ask_levels,
        best_bid=best_bid,
        best_ask=best_ask,
        mid=(best_bid + best_ask) / 2,
        spread_bps=Decimal(10000) * (best_ask - best_bid) / ((best_bid + best_ask) / 2),
        limit_up=None,
        limit_down=None,
        orderbook_ts=BASE_TIME,
        price_currency="rub",
    )


def test_depth_facts_splits_queue_from_the_wall() -> None:
    """Уровни лучше цены идут в объём на пути, уровень ровно по цене — в очередь."""
    book = make_book_with_levels(
        bids=[("300.05", "100"), ("300.00", "40"), ("299.99", "10")],
        asks=[("300.15", "100")],
    )

    facts = depth_facts(book, "buy", Decimal("300.00"))

    assert facts.queue_ahead_lots == Decimal("40")
    assert facts.volume_to_price_lots == Decimal("100"), "уровень ниже цены в путь не попадает"
    assert facts.depth_truncated is False


def test_depth_facts_reports_zero_queue_when_level_is_absent() -> None:
    """Нет уровня по цене — очередь нулевая: это факт, а не предположение."""
    book = make_book_with_levels(
        bids=[("300.05", "100"), ("299.90", "10")],
        asks=[("300.15", "100")],
    )

    facts = depth_facts(book, "buy", Decimal("300.00"))

    assert facts.queue_ahead_lots == Decimal("0")
    assert facts.volume_to_price_lots == Decimal("100")
    assert facts.depth_truncated is False


def test_depth_facts_marks_truncation_when_levels_run_out() -> None:
    """Уровни кончились, не дойдя до цены: объём может быть больше видимого."""
    book = make_book_with_levels(
        bids=[("300.05", "100"), ("300.04", "50")],
        asks=[("300.15", "100")],
    )

    facts = depth_facts(book, "buy", Decimal("299.00"))

    assert facts.volume_to_price_lots == Decimal("150")
    assert facts.queue_ahead_lots == Decimal("0")
    assert facts.depth_truncated is True


def test_depth_facts_uses_the_order_side() -> None:
    """Покупка смотрит на биды, продажа — на аски."""
    book = make_book_with_levels(
        bids=[("300.05", "100"), ("300.00", "40")],
        asks=[("300.15", "70"), ("300.20", "30")],
    )

    buy = depth_facts(book, "buy", Decimal("300.00"))
    sell = depth_facts(book, "sell", Decimal("300.20"))

    assert (buy.queue_ahead_lots, buy.volume_to_price_lots) == (Decimal("40"), Decimal("100"))
    assert (sell.queue_ahead_lots, sell.volume_to_price_lots) == (Decimal("30"), Decimal("70"))
    assert sell.depth_truncated is False


def test_depth_facts_ignores_levels_worse_than_price() -> None:
    """Уровни хуже цены в расчёт не идут: цена до них не относится."""
    book = make_book_with_levels(
        bids=[("300.05", "100"), ("300.00", "40"), ("299.50", "999")],
        asks=[("300.15", "100")],
    )

    facts = depth_facts(book, "buy", Decimal("300.00"))

    assert facts.volume_to_price_lots == Decimal("100")


def test_build_alternative_carries_depth_facts_of_its_price() -> None:
    """Факты в альтернативе описывают именно её цену."""
    book = make_book_with_levels(
        bids=[("300.05", "100"), ("300.00", "40"), ("299.95", "25")],
        asks=[("300.15", "100")],
    )
    candles = make_candles(30, low="299.90", high="300.20")

    alternative = build_alternative(
        book,
        candles,
        side="buy",
        tick=Decimal("0.05"),
        horizon_minutes=5,
        as_is_total_bps=Decimal("3"),
        as_is_filled_lots=Decimal(10),
    )

    assert alternative is not None
    expected = depth_facts(book, "buy", alternative.price)
    assert alternative.queue_ahead_lots == expected.queue_ahead_lots
    assert alternative.volume_to_price_lots == expected.volume_to_price_lots
    assert alternative.depth_truncated == expected.depth_truncated


def test_depth_facts_does_not_trust_level_order() -> None:
    """Порядок уровней не гарантирован: расчёт обязан сортировать, а не верить входу."""
    book = make_book_with_levels(
        bids=[("299.95", "25"), ("300.05", "100"), ("300.00", "40")],
        asks=[("300.20", "30"), ("300.15", "70")],
    )

    facts = depth_facts(book, "buy", Decimal("300.00"))

    assert facts.queue_ahead_lots == Decimal("40")
    assert facts.volume_to_price_lots == Decimal("100")
    assert facts.depth_truncated is False


def test_depth_facts_sums_duplicate_price_levels() -> None:
    """Два уровня с одной ценой — это одна очередь, а не только первый уровень."""
    book = make_book_with_levels(
        bids=[("300.05", "100"), ("300.00", "40"), ("300.00", "15")],
        asks=[("300.15", "100")],
    )

    facts = depth_facts(book, "buy", Decimal("300.00"))

    assert facts.queue_ahead_lots == Decimal("55")


def test_depth_facts_marks_empty_side_as_truncated() -> None:
    """Пустая сторона — глубины не видели вовсе: это усечение, а не «до цены дошли»."""
    book = make_book_with_levels(bids=[("300.05", "100")], asks=[("300.15", "100")])
    empty = OrderBookView(
        bids=(),
        asks=book.asks,
        best_bid=Decimal("300.05"),
        best_ask=Decimal("300.15"),
        mid=book.mid,
        spread_bps=book.spread_bps,
        limit_up=None,
        limit_down=None,
        orderbook_ts=BASE_TIME,
        price_currency="rub",
    )

    facts = depth_facts(empty, "buy", Decimal("300.00"))

    assert facts.queue_ahead_lots == Decimal("0")
    assert facts.volume_to_price_lots == Decimal("0")
    assert facts.depth_truncated is True


def test_depth_facts_rejects_unknown_side() -> None:
    """Сторона проверяется так же, как у соседних функций модуля."""
    from app.execution.book import ExecutionError

    book = make_book_with_levels(bids=[("300.05", "100")], asks=[("300.15", "100")])

    with pytest.raises(ExecutionError):
        depth_facts(book, "sideways", Decimal("300.00"))  # type: ignore[arg-type]
