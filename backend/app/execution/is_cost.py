# START_MODULE_CONTRACT
#   PURPOSE: Разложить implementation shortfall на задержку, влияние, неисполнение, комиссию и тайминг.
#   SCOPE: delayBps, impactBps, opportunityBps, feesBps, timingBps, totalBps, totalRub по формуле спеки.
#           Проход по стакану — в M-WALK-THE-BOOK, вероятность исполнения — в M-EXECUTION-ALTERNATIVES.
#   DEPENDS: M-WALK-THE-BOOK
#   LINKS: M-IS-DECOMPOSITION, V-M-IS-DECOMPOSITION
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   IsBreakdown - компоненты IS и итог в базисных пунктах и рублях
#   Side - сторона заявки buy или sell
#   decompose_is - разложить издержки заявки на компоненты
#   order_notional - стоимость заявки: лоты, лот, цена
#   total_cost_rub - итоговые издержки в рублях
# END_MODULE_MAP
"""Разложение implementation shortfall.

Компоненты считаются от середины стакана на момент снимка. Для продажи знак каждого компонента
инвертируется так, чтобы положительное значение всегда означало издержки, а не выгоду.
timingBps в pre-trade равен нулю по построению: это место для post-trade C-005.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from app.execution.book import BPS, ZERO, WalkResult

Side = Literal["buy", "sell"]


# START_CONTRACT: IsBreakdown
#   PURPOSE: Хранить компоненты IS и их сумму.
#   INPUTS: { delay_bps: Decimal, impact_bps: Decimal, opportunity_bps: Decimal, fees_bps: Decimal,
#             timing_bps: Decimal, total_bps: Decimal, total_rub: Decimal }
#   OUTPUTS: { IsBreakdown - разложение }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: IsBreakdown
@dataclass(frozen=True)
class IsBreakdown:
    delay_bps: Decimal
    impact_bps: Decimal
    opportunity_bps: Decimal
    fees_bps: Decimal
    timing_bps: Decimal
    total_bps: Decimal
    total_rub: Decimal


# START_CONTRACT: order_notional
#   PURPOSE: Стоимость заявки: лоты переводятся в бумаги и умножаются на цену. Одна формула на проект.
#   INPUTS: { quantity: Decimal - лоты, lot_size: Decimal - бумаг в лоте, price: Decimal - цена бумаги }
#   OUTPUTS: { Decimal - стоимость заявки в рублях }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: order_notional
def order_notional(quantity: Decimal, lot_size: Decimal, price: Decimal) -> Decimal:
    """Стоимость заявки: без размера лота рубли расходятся с номиналом в разы."""
    return quantity * lot_size * price


# START_CONTRACT: total_cost_rub
#   PURPOSE: Перевести базисные пункты в рубли издержек по стоимости заявки.
#   INPUTS: { total_bps: Decimal - издержки в базисных пунктах, notional: Decimal - стоимость заявки }
#   OUTPUTS: { Decimal - издержки в рублях }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: total_cost_rub
def total_cost_rub(total_bps: Decimal, notional: Decimal) -> Decimal:
    """Рубли издержек: база — стоимость заявки, а не цена одной бумаги."""
    return total_bps / BPS * notional


# START_CONTRACT: decompose_is
#   PURPOSE: Посчитать компоненты IS по формуле спеки и проверить инвариант суммы.
#   INPUTS: { mid: Decimal - середина на снимке, first_price: Decimal - цена первого задетого уровня,
#             walk: WalkResult - результат прохода, quantity: Decimal - объём заявки в лотах,
#             lot_size: Decimal - бумаг в лоте, fee: Decimal - комиссия в рублях, side: buy | sell }
#   OUTPUTS: { IsBreakdown - компоненты и итог }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: decompose_is
def decompose_is(
    *,
    mid: Decimal,
    first_price: Decimal,
    walk: WalkResult,
    quantity: Decimal,
    lot_size: Decimal,
    fee: Decimal,
    side: Side,
) -> IsBreakdown:
    if mid <= ZERO:
        raise ValueError(f"Середина стакана должна быть положительной, получено {mid}")
    if quantity <= ZERO:
        raise ValueError(f"Объём заявки должен быть положительным, получено {quantity}")
    if lot_size <= ZERO:
        raise ValueError(f"Размер лота должен быть положительным, получено {lot_size}")
    if side not in ("buy", "sell"):
        raise ValueError(f"Неизвестная сторона заявки: {side}")

    if walk.filled_lots <= ZERO:
        # Немедленного исполнения нет: это не сделка по цене лимита, поэтому IS нулевой,
        # а неисполнение показывается отдельным warning в карточке.
        return IsBreakdown(
            delay_bps=ZERO,
            impact_bps=ZERO,
            opportunity_bps=ZERO,
            fees_bps=ZERO,
            timing_bps=ZERO,
            total_bps=ZERO,
            total_rub=ZERO,
        )

    # Стоимость заявки по цене решения: лоты умножаются на бумаг в лоте, иначе база
    # отличается от номинала в размер лота (SBER, GAZP и другие бумаги с лотом больше единицы).
    notional = order_notional(quantity, lot_size, mid)

    sign = Decimal(1) if side == "buy" else Decimal(-1)
    delay_bps = sign * BPS * (first_price - mid) / mid
    impact_bps = sign * BPS * (walk.vwap - first_price) / mid

    uncovered = (quantity - walk.filled_lots) / quantity
    opportunity_bps = uncovered * walk.impact_extra_bps

    fees_bps = BPS * fee / notional
    timing_bps = ZERO

    total_bps = delay_bps + impact_bps + opportunity_bps + fees_bps + timing_bps
    return IsBreakdown(
        delay_bps=delay_bps,
        impact_bps=impact_bps,
        opportunity_bps=opportunity_bps,
        fees_bps=fees_bps,
        timing_bps=timing_bps,
        total_bps=total_bps,
        total_rub=total_cost_rub(total_bps, notional),
    )
