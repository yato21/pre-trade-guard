"""T-007: разложение implementation shortfall."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.execution.book import WalkResult
from app.execution.is_cost import decompose_is, total_cost_rub

MID = Decimal("300.10")
QUANTITY = Decimal(100)
LOT_SIZE = Decimal(10)


def walk(
    vwap: str = "300.24",
    filled: str = "100",
    impact: str = "0",
    estimated: bool = False,
    worst: str = "300.40",
) -> WalkResult:
    return WalkResult(
        vwap=Decimal(vwap),
        filled_lots=Decimal(filled),
        coverage=Decimal(filled) / QUANTITY,
        slippage_bps=Decimal("4.67"),
        worst_price=Decimal(worst),
        impact_extra_bps=Decimal(impact),
        impact_extra_range_bps=(Decimal(impact) / 2, Decimal(impact) * 3 / 2) if estimated else None,
        estimated=estimated,
    )


def test_buy_components_match_formula() -> None:
    breakdown = decompose_is(
        mid=MID,
        first_price=Decimal("300.15"),
        walk=walk(),
        quantity=QUANTITY,
        lot_size=LOT_SIZE,
        fee=Decimal("1.35"),
        side="buy",
    )

    assert float(breakdown.delay_bps) == pytest.approx(1.6661, abs=1e-3)
    assert float(breakdown.impact_bps) == pytest.approx(2.9990, abs=1e-3)
    assert breakdown.opportunity_bps == 0
    # Комиссия 1.35 ₽ на стоимость заявки 300 100 ₽ (100 лотов по 10 бумаг).
    assert float(breakdown.fees_bps) == pytest.approx(0.045, abs=1e-3)
    assert breakdown.timing_bps == 0
    assert len(str(breakdown.delay_bps)) > 1


def test_components_sum_to_total() -> None:
    breakdown = decompose_is(
        mid=MID,
        first_price=Decimal("300.15"),
        walk=walk(),
        quantity=QUANTITY,
        lot_size=LOT_SIZE,
        fee=Decimal("1.35"),
        side="buy",
    )

    components = (
        breakdown.delay_bps
        + breakdown.impact_bps
        + breakdown.opportunity_bps
        + breakdown.fees_bps
        + breakdown.timing_bps
    )
    assert abs(components - breakdown.total_bps) < Decimal("0.01")


def test_sell_mirror_keeps_components_positive() -> None:
    breakdown = decompose_is(
        mid=MID,
        first_price=Decimal("300.05"),
        walk=walk(vwap="300.00", worst="300.00"),
        quantity=QUANTITY,
        lot_size=LOT_SIZE,
        fee=Decimal("1.35"),
        side="sell",
    )

    assert breakdown.delay_bps > 0
    assert breakdown.impact_bps > 0
    assert breakdown.total_bps > 0
    assert breakdown.total_rub > 0
    assert float(breakdown.delay_bps) == pytest.approx(1.6661, abs=1e-3)
    assert float(breakdown.impact_bps) == pytest.approx(1.6661, abs=1e-3)


def test_partial_fill_adds_opportunity_without_extra_1e4() -> None:
    breakdown = decompose_is(
        mid=MID,
        first_price=Decimal("300.15"),
        walk=walk(vwap="300.15", filled="50", impact="20", estimated=True),
        quantity=QUANTITY,
        lot_size=LOT_SIZE,
        fee=Decimal("0"),
        side="buy",
    )

    assert breakdown.opportunity_bps == Decimal("10")
    assert breakdown.total_bps == pytest.approx(
        breakdown.delay_bps + breakdown.impact_bps + Decimal("10"), abs=Decimal("0.01")
    )


def test_cost_base_is_order_notional() -> None:
    """База издержек — стоимость заявки с лотом, поэтому комиссия и итог согласованы."""
    fee = Decimal("1.35")
    breakdown = decompose_is(
        mid=MID,
        first_price=Decimal("300.15"),
        walk=walk(),
        quantity=QUANTITY,
        lot_size=LOT_SIZE,
        fee=fee,
        side="buy",
    )

    notional = QUANTITY * LOT_SIZE * MID  # 300 100 ₽
    # Комиссия в рублях, восстановленная из базисных пунктов, равна комиссии брокера.
    fees_from_bps = breakdown.fees_bps / Decimal(10000) * notional
    assert fees_from_bps == pytest.approx(fee, abs=Decimal("0.01"))
    # Итог в рублях — это та же база, а не цена одной бумаги.
    assert breakdown.total_rub == pytest.approx(
        breakdown.total_bps / Decimal(10000) * notional, abs=Decimal("0.01")
    )
    assert breakdown.total_rub > fee, "издержки не могут быть меньше собственной комиссии"
    assert total_cost_rub(Decimal("10"), notional) == Decimal("300.100")


def test_invalid_arguments_are_rejected() -> None:
    with pytest.raises(ValueError):
        decompose_is(
            mid=Decimal(0),
            first_price=Decimal("300.15"),
            walk=walk(),
            quantity=QUANTITY,
            lot_size=LOT_SIZE,
            fee=Decimal("0"),
            side="buy",
        )
    with pytest.raises(ValueError):
        decompose_is(
            mid=MID,
            first_price=Decimal("300.15"),
            walk=walk(),
            quantity=Decimal(0),
            lot_size=LOT_SIZE,
            fee=Decimal("0"),
            side="buy",
        )
    with pytest.raises(ValueError):
        decompose_is(
            mid=MID,
            first_price=Decimal("300.15"),
            walk=walk(),
            quantity=QUANTITY,
            lot_size=Decimal(0),
            fee=Decimal("0"),
            side="buy",
        )


def test_zero_fill_does_not_report_execution_cost() -> None:
    breakdown = decompose_is(
        mid=MID,
        first_price=Decimal("300.15"),
        walk=walk(vwap="300.10", filled="0", estimated=True),
        quantity=QUANTITY,
        lot_size=LOT_SIZE,
        fee=Decimal("1.35"),
        side="buy",
    )

    assert breakdown.total_bps == 0
    assert breakdown.total_rub == 0
    assert breakdown.fees_bps == 0
