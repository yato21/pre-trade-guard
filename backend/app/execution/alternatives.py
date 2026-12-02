# START_MODULE_CONTRACT
#   PURPOSE: Подобрать альтернативную лимитную цену по сетке тиков с вероятностью исполнения.
#   SCOPE: P(fill, p, tau) по минутным свечам, drift(k) из таблицы спеки, E[C](k), p* и deltaVsAsIsBps,
#           факты снимка стакана для выбранной цены: объём на цене и объём на пути до неё.
#           Немедленное исполнение и IS — в M-WALK-THE-BOOK и M-IS-DECOMPOSITION.
#   DEPENDS: M-MARKET-SNAPSHOT, M-WALK-THE-BOOK
#   LINKS: M-EXECUTION-ALTERNATIVES, V-M-EXECUTION-ALTERNATIVES
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   Alternative - альтернативная цена с вероятностью исполнения и ожидаемыми издержками
#   DepthFacts - факты стакана для цены: очередь на уровне и объём на пути до него
#   depth_facts - посчитать факты стакана для цены и стороны
#   FillEstimate - вероятность исполнения и число окон
#   fill_probability - доля неперекрывающихся окон, где цена достижима
#   drift - неблагоприятный дрейф в б.п. с линейной интерполяцией таблицы
#   grid_prices - цены сетки от лучшей цены своей стороны в сторону улучшения
#   expected_cost_bps - E[C](k) в базисных пунктах
#   build_alternative - подобрать p* и вернуть альтернативу или None
#   DRIFT_POINTS - таблица дрейфа из спеки
#   DRIFT_SLOPE - наклон за пределами десяти тиков
#   MAX_GRID_K - верхняя граница сетки
#   WARNING_UPPER_BOUND - оговорка про верхнюю границу вероятности
# END_MODULE_MAP
"""Альтернативное лимитное исполнение.

Вероятность исполнения — доля неперекрывающихся окон tau, в которых цена заявки была достижима.
Позиция в очереди не моделируется, поэтому вероятность — верхняя граница, что попадает в warnings.
Расчёт детерминирован: тот же снимок и те же свечи дают тот же p*.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from app.execution.book import ExecutionError, ordered_levels
from app.market.snapshot import Candle, OrderBookView, windows
from app.scalars import BPS, ZERO, Side

MAX_GRID_K = 10
DRIFT_SLOPE = Decimal("0.42")
DRIFT_POINTS: tuple[tuple[int, Decimal], ...] = (
    (0, Decimal("0.04")),
    (1, Decimal("0.46")),
    (3, Decimal("1.53")),
    (5, Decimal("2.26")),
    (10, Decimal("4.21")),
)
WARNING_UPPER_BOUND = "Вероятность исполнения — верхняя граница: позиция в очереди не моделируется."


@dataclass(frozen=True)
class FillEstimate:
    probability: Decimal
    windows: int


@dataclass(frozen=True)
class DepthFacts:
    """Факты снимка стакана для конкретной цены: очередь на уровне и объём на пути до него."""

    queue_ahead_lots: Decimal
    volume_to_price_lots: Decimal
    depth_truncated: bool


@dataclass(frozen=True)
class Alternative:
    price: Decimal
    expected_fill_probability: Decimal
    expected_cost_bps: Decimal
    delta_vs_as_is_bps: Decimal | None
    horizon_minutes: int
    grid_size: int
    estimated: bool
    queue_ahead_lots: Decimal
    volume_to_price_lots: Decimal
    depth_truncated: bool


# START_CONTRACT: depth_facts
#   PURPOSE: Посчитать по снимку стакана, сколько лотов лежит по цене и сколько рынку пройти
#     до неё. Это факты снимка, а не оценка исполнения: лежащий объём не равен будущему потоку.
#   INPUTS: { book: OrderBookView - снимок стакана, side: buy | sell - сторона заявки,
#             price: Decimal - цена альтернативы }
#   OUTPUTS: { DepthFacts - объём на цене, объём на пути, признак усечения }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: depth_facts
def depth_facts(book: OrderBookView, side: Side, price: Decimal) -> DepthFacts:
    if side not in ("buy", "sell"):
        raise ExecutionError(f"Неизвестная сторона заявки: {side}")
    # Порядок уровней не гарантирован поставщиком: та же расстановка, что и в проходе по стакану.
    # Покупка смотрит на свою сторону книги — bids от лучшей цены, продажа — на asks.
    levels = ordered_levels(book.bids, descending=True) if side == "buy" else ordered_levels(book.asks)
    queue_ahead = ZERO
    volume_to_price = ZERO
    # Пустая сторона означает, что глубины мы не видели вовсе: это тоже усечение.
    depth_truncated = True
    for level in levels:
        better = level.price > price if side == "buy" else level.price < price
        if better:
            volume_to_price += level.quantity
            continue
        if level.price == price:
            # Уровней с одной ценой может быть несколько: суммируем, а не останавливаемся.
            queue_ahead += level.quantity
            depth_truncated = False
            continue
        depth_truncated = False
        break
    return DepthFacts(
        queue_ahead_lots=queue_ahead,
        volume_to_price_lots=volume_to_price,
        depth_truncated=depth_truncated,
    )


# START_CONTRACT: fill_probability
#   PURPOSE: Посчитать долю окон tau, в которых цена заявки была достижима.
#   INPUTS: { candles: Sequence[Candle] - минутные свечи, side: buy | sell,
#             price: Decimal - цена лимитной заявки, minutes: int - длина окна }
#   OUTPUTS: { FillEstimate - вероятность и число окон }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: fill_probability
def fill_probability(candles: Sequence[Candle], side: Side, price: Decimal, minutes: int) -> FillEstimate:
    if not candles:
        return FillEstimate(probability=ZERO, windows=0)
    if side not in ("buy", "sell"):
        raise ValueError(f"Неизвестная сторона заявки: {side}")

    split = windows(candles, minutes)
    if not split:
        return FillEstimate(probability=ZERO, windows=0)

    hit = 0
    for window in split:
        if side == "buy":
            if min(candle.low for candle in window) <= price:
                hit += 1
        else:
            if max(candle.high for candle in window) >= price:
                hit += 1
    return FillEstimate(probability=Decimal(hit) / Decimal(len(split)), windows=len(split))


# START_CONTRACT: drift
#   PURPOSE: Вернуть неблагоприятный дрейф в б.п. для шага сетки k с интерполяцией и наклоном.
#   INPUTS: { k: Decimal - шаг сетки в тиках }
#   OUTPUTS: { Decimal - дрейф в базисных пунктах }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: drift
def drift(k: Decimal) -> Decimal:
    if k < ZERO:
        raise ValueError(f"Шаг сетки не может быть отрицательным: {k}")
    points = DRIFT_POINTS
    if k >= Decimal(points[-1][0]):
        base_k, base_value = points[-1]
        return base_value + (k - Decimal(base_k)) * DRIFT_SLOPE
    for (left_k, left_value), (right_k, right_value) in zip(points, points[1:]):
        if Decimal(left_k) <= k <= Decimal(right_k):
            span = Decimal(right_k - left_k)
            ratio = (k - Decimal(left_k)) / span
            return left_value + (right_value - left_value) * ratio
    return points[0][1]


# START_CONTRACT: grid_prices
#   PURPOSE: Построить сетку цен от лучшей цены своей стороны в сторону улучшения с учётом лимитов.
#   INPUTS: { book: OrderBookView - стакан, side: buy | sell, tick: Decimal - шаг цены }
#   OUTPUTS: { list[Decimal] - цены сетки от k = 0 }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: grid_prices
def grid_prices(book: OrderBookView, side: Side, tick: Decimal) -> list[Decimal]:
    if tick <= ZERO:
        raise ValueError(f"Шаг цены должен быть положительным, получено {tick}")
    prices: list[Decimal] = []
    for step in range(MAX_GRID_K + 1):
        price = book.best_bid - step * tick if side == "buy" else book.best_ask + step * tick
        if side == "buy" and book.limit_down is not None and price < book.limit_down:
            break
        if side == "sell" and book.limit_up is not None and price > book.limit_up:
            break
        prices.append(price)
    return prices


# START_CONTRACT: expected_cost_bps
#   PURPOSE: Посчитать E[C](k) в б.п. как вероятность, умноженную на цену относительно середины плюс дрейф.
#   INPUTS: { probability: Decimal - вероятность исполнения, price: Decimal - цена сетки,
#             mid: Decimal - середина стакана, k: Decimal - шаг сетки, side: buy | sell }
#   OUTPUTS: { Decimal - ожидаемые издержки в б.п. }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: expected_cost_bps
def expected_cost_bps(probability: Decimal, price: Decimal, mid: Decimal, k: Decimal, side: Side) -> Decimal:
    if mid <= ZERO:
        raise ValueError(f"Середина стакана должна быть положительной, получено {mid}")
    sign = Decimal(1) if side == "buy" else Decimal(-1)
    price_bps = sign * BPS * (price - mid) / mid
    return probability * (price_bps + drift(k))


# START_CONTRACT: build_alternative
#   PURPOSE: Пройти сетку, посчитать E[C] для каждой цены и вернуть лучшую альтернативу.
#   Сравнение с текущей заявкой считается на одной базе: полные ожидаемые издержки альтернативы
#   (E[C] плюс комиссии) минус полные издержки текущей заявки. Прежняя версия сравнивала
#   проскальзывание текущей заявки с E[C] альтернативы — разные величины (C-032).
#   INPUTS: { book: OrderBookView - стакан, candles: Sequence[Candle] - минутные свечи,
#             side: buy | sell, tick: Decimal - шаг цены, horizon_minutes: int - окно tau,
#             as_is_total_bps: Decimal - полные издержки текущей заявки, fees_bps: Decimal - её комиссии,
#             as_is_filled_lots: Decimal - сколько лотов исполнено сейчас: при нуле дельта не считается }
#   OUTPUTS: { Alternative | None - лучшая альтернатива или None, если свечей нет }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: build_alternative
def build_alternative(
    book: OrderBookView,
    candles: Sequence[Candle],
    *,
    side: Side,
    tick: Decimal,
    horizon_minutes: int,
    as_is_total_bps: Decimal,
    fees_bps: Decimal = ZERO,
    as_is_filled_lots: Decimal,
) -> Alternative | None:
    if not candles or horizon_minutes < 1:
        return None

    prices = grid_prices(book, side, tick)
    if not prices:
        return None

    best_price: Decimal | None = None
    best_cost: Decimal | None = None
    best_probability = ZERO

    for step, price in enumerate(prices):
        estimate = fill_probability(candles, side, price, horizon_minutes)
        if estimate.windows == 0:
            return None
        cost = expected_cost_bps(estimate.probability, price, book.mid, Decimal(step), side)
        if best_cost is None or cost < best_cost:
            best_cost = cost
            best_price = price
            best_probability = estimate.probability

    if best_price is None or best_cost is None:
        return None

    facts = depth_facts(book, side, best_price)
    return Alternative(
        price=best_price,
        expected_fill_probability=best_probability,
        expected_cost_bps=best_cost,
        # Неисполненную заявку с альтернативой не сравниваем: «дешевле» для сделки,
        # которой не было, — ложное сообщение (T-001 бандла C-034).
        delta_vs_as_is_bps=(
            best_cost + fees_bps - as_is_total_bps if as_is_filled_lots > ZERO else None
        ),
        horizon_minutes=horizon_minutes,
        grid_size=len(prices),
        estimated=True,
        queue_ahead_lots=facts.queue_ahead_lots,
        volume_to_price_lots=facts.volume_to_price_lots,
        depth_truncated=facts.depth_truncated,
    )
