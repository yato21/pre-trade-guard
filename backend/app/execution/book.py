# START_MODULE_CONTRACT
#   PURPOSE: Пройти заявкой по видимому стакану и оценить остаток степенным законом.
#   SCOPE: q_i, D_k, VWAP, coverage, slippageBps, worstPrice, filledLots и impactExtraBps.
#           Расчёт вероятности исполнения и альтернативы — в других модулях.
#   DEPENDS: M-MARKET-SNAPSHOT
#   LINKS: M-WALK-THE-BOOK, V-M-WALK-THE-BOOK
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   ExecutionError - заявка или стакан непригодны для расчёта
#   WalkResult - результат прохода: VWAP, покрытие, проскальзывание, худшая цена, экстраполяция
#   walk_the_book - пройти по уровням и посчитать проскальзывание
#   extrapolated_impact - степенной закон для остатка за видимым объёмом
#   ordered_levels - уровни в порядке обхода от лучшей цены
#   LEVEL_DELTA - показатель степени delta из спеки
#   RANGE_FACTOR - половина ширины диапазона экстраполяции
# END_MODULE_MAP
"""Проход по стакану.

Функции чистые: на вход только снимок и параметры заявки, внутри Decimal, без сети, часов и случайности.
Положительное проскальзывание всегда означает цену хуже середины — и для покупки, и для продажи.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from app.market.snapshot import Level, OrderBookView
from app.scalars import BPS, ZERO, Side

LEVEL_DELTA = Decimal("0.5")
RANGE_FACTOR = Decimal("0.5")


class ExecutionError(RuntimeError):
    """Заявка или стакан непригодны: нулевой объём, пустой стакан, нет данных для экстраполяции."""


# START_CONTRACT: WalkResult
#   PURPOSE: Хранить результат прохода по стакану вместе с оценкой остатка.
#   INPUTS: { vwap: Decimal, filled_lots: Decimal, coverage: Decimal, slippage_bps: Decimal,
#             worst_price: Decimal, impact_extra_bps: Decimal,
#             impact_extra_range_bps: tuple[Decimal, Decimal] | None, estimated: bool }
#   OUTPUTS: { WalkResult - результат }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: WalkResult
@dataclass(frozen=True)
class WalkResult:
    vwap: Decimal
    filled_lots: Decimal
    coverage: Decimal
    slippage_bps: Decimal
    worst_price: Decimal
    impact_extra_bps: Decimal
    impact_extra_range_bps: tuple[Decimal, Decimal] | None
    estimated: bool


# START_CONTRACT: extrapolated_impact
#   PURPOSE: Оценить проскальзывание невидимого остатка по степенному закону с delta 0,5.
#   INPUTS: { remaining: Decimal - лоты за видимым объёмом, sigma_d: Decimal - стд. отклонение дневных доходностей,
#             volume_d: Decimal - средний дневной объём в тех же единицах, delta: Decimal - показатель степени }
#   OUTPUTS: { Decimal - impactExtraBps в базисных пунктах }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: extrapolated_impact
def extrapolated_impact(remaining: Decimal, sigma_d: Decimal, volume_d: Decimal, delta: Decimal = LEVEL_DELTA) -> Decimal:
    if remaining <= ZERO:
        return ZERO
    if sigma_d < ZERO or volume_d < ZERO:
        # Отрицательные значения из биржи не приходят: это поломка разбора, а не свойство данных.
        raise ExecutionError("Данные о движении цены или объёме пришли некорректными")
    if sigma_d == ZERO or volume_d == ZERO:
        # Нет движения или объёма: остаток не оценён, удар считаем нулевым, признак оценки
        # выставляет вызывающий. Отказ здесь отклонял бы валидную заявку как неверный запрос.
        return ZERO
    ratio = remaining / volume_d
    return BPS * sigma_d * (ratio ** delta)


# START_CONTRACT: walk_the_book
#   PURPOSE: Пройти заявкой по уровням стакана и посчитать VWAP, покрытие и проскальзывание.
#   INPUTS: { book: OrderBookView - снимок стакана, side: buy | sell - сторона заявки,
#             quantity: Decimal - объём заявки в лотах, sigma_d: Decimal | None, volume_d: Decimal | None,
#             delta: Decimal - показатель экстраполяции, limit_price: Decimal | None - предел лимита }
#   OUTPUTS: { WalkResult - VWAP, покрытие, проскальзывание, худшая цена и оценка остатка }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: walk_the_book
def walk_the_book(
    book: OrderBookView,
    side: Side,
    quantity: Decimal,
    sigma_d: Decimal | None = None,
    volume_d: Decimal | None = None,
    delta: Decimal = LEVEL_DELTA,
    allow_unknown_extrapolation: bool = False,
    limit_price: Decimal | None = None,
) -> WalkResult:
    if quantity <= ZERO:
        raise ExecutionError(f"Объём заявки должен быть положительным, получено {quantity}")
    if side not in ("buy", "sell"):
        raise ExecutionError(f"Неизвестная сторона заявки: {side}")

    levels = ordered_levels(book.asks) if side == "buy" else ordered_levels(book.bids, descending=True)
    mid = book.mid
    if mid <= ZERO:
        raise ExecutionError("Середина стакана не положительна")
    filled = ZERO
    cost = ZERO
    worst_price = ZERO
    remaining = quantity

    for level in levels:
        if remaining <= ZERO:
            break
        if limit_price is not None:
            if side == "buy" and level.price > limit_price:
                break
            if side == "sell" and level.price < limit_price:
                break
        take = level.quantity if level.quantity < remaining else remaining
        if take <= ZERO:
            continue
        filled += take
        cost += level.price * take
        worst_price = level.price
        remaining -= take

    if filled <= ZERO:
        if limit_price is not None:
            return WalkResult(
                vwap=limit_price,
                filled_lots=ZERO,
                coverage=ZERO,
                slippage_bps=ZERO,
                worst_price=limit_price,
                impact_extra_bps=ZERO,
                impact_extra_range_bps=None,
                estimated=True,
            )
        raise ExecutionError("Видимый объём стакана нулевой: проход невозможен")

    vwap = cost / filled

    if side == "buy":
        slippage = BPS * (vwap - mid) / mid
    else:
        slippage = BPS * (mid - vwap) / mid

    coverage = filled / quantity
    if remaining > ZERO and limit_price is not None:
        # Лимит не разрешает идти за цену: остаток не экстраполируется, он остаётся в заявке.
        impact = ZERO
        impact_range = None
        estimated = True
    elif remaining > ZERO:
        if sigma_d is None or volume_d is None:
            if not allow_unknown_extrapolation:
                raise ExecutionError("Для остатка за видимым объёмом не хватает данных о движении цены и объёме")
            return WalkResult(
                vwap=vwap,
                filled_lots=filled,
                coverage=coverage,
                slippage_bps=slippage,
                worst_price=worst_price,
                impact_extra_bps=ZERO,
                impact_extra_range_bps=None,
                estimated=True,
            )
        impact = extrapolated_impact(remaining, sigma_d, volume_d, delta)
        # Нулевой удар означает «не оценено», а не «точно ноль»: интервал не показываем.
        impact_range = None if impact == ZERO else (impact * (1 - RANGE_FACTOR), impact * (1 + RANGE_FACTOR))
        estimated = True
    else:
        impact = ZERO
        impact_range = None
        estimated = False

    return WalkResult(
        vwap=vwap,
        filled_lots=filled,
        coverage=coverage,
        slippage_bps=slippage,
        worst_price=worst_price,
        impact_extra_bps=impact,
        impact_extra_range_bps=impact_range,
        estimated=estimated,
    )


# START_CONTRACT: ordered_levels
#   PURPOSE: Расставить уровни в порядке обхода от лучшей цены: покупка идёт по возрастанию,
#     продажа — по убыванию. Порядок уровней не гарантирован поставщиком.
#   INPUTS: { levels: Sequence[Level] - уровни одной стороны стакана,
#             descending: bool - обходить от большей цены к меньшей }
#   OUTPUTS: { tuple[Level, ...] - уровни от лучшей цены }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: ordered_levels
def ordered_levels(levels: Sequence[Level], *, descending: bool = False) -> tuple[Level, ...]:
    """Единый порядок обхода уровней: им пользуются и проход по стакану, и факты глубины."""
    return tuple(sorted(levels, key=lambda level: level.price, reverse=descending))
