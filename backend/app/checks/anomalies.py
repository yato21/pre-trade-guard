# START_MODULE_CONTRACT
#   PURPOSE: Пометить аномалии заявки для карточки: перекос спреда против собственной истории,
#     нетипичное движение цены, близкое событие, концентрация.
#   SCOPE: Пороги, сравнения и формулировка записи без оценок и советов. Данные приходят
#     параметрами: модуль не ходит в сеть, не знает про MCP и не решает, что делать дальше.
#   DEPENDS: none
#   LINKS: M-ANOMALY-DETECTOR, V-M-ANOMALY-DETECTOR
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   Anomaly - запись аномалии: вид, важность, фактические значения, сообщение и окно наблюдения
#   SPREAD_MIN_BPS - нижняя граница спреда, ниже которой перекос не считается аномалией
#   SPREAD_SKEW_FACTOR - во сколько раз спред должен превысить типичный ход цены за минуту
#   PRICE_MOVE_SIGMA - порог движения цены в сигмах минутных доходностей
#   EVENT_WINDOW_DAYS - окно близкого события в днях
#   WINDOW_CANDLES - сколько минутных свечей берём как собственную историю инструмента
#   BPS - базисный пункт как отношение для расчёта размаха свечи
#   SEVERITY_INFO - важность аномалии: сведения
#   SEVERITY_WARNING - важность аномалии: предупреждение
#   SEVERITY_CRITICAL - важность аномалии: критично
#   spread_skew_anomaly - перекос спреда против обычного хода цены
#   price_move_anomaly - нетипичное движение цены за горизонт
#   near_event_anomaly - близкое событие по бумаге
#   concentration_anomaly - концентрация выше порога
#   detect_anomalies - найти аномалии по данным проверки
#   anomaly_records - записи аномалий для ответа контракта
# END_MODULE_MAP
"""Аномалии заявки: отклонения от собственной нормы инструмента.

Пороги стартовые и намеренно низкие: их задача — дать живой случай на демонстрации, а частоту
срабатывания показывает калибровка на записях. Значения меняются по замеру без ADR.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from statistics import median
from typing import Any, Iterable, Mapping, Sequence

from app.checks.thresholds import Thresholds
from app.market.snapshot import Candle, OrderBookView

BPS = Decimal(10000)

SPREAD_MIN_BPS = 5.0
SPREAD_SKEW_FACTOR = 2.0
PRICE_MOVE_SIGMA = 1.5
EVENT_WINDOW_DAYS = 7
WINDOW_CANDLES = 60

SEVERITY_INFO = "info"
SEVERITY_WARNING = "warning"
SEVERITY_CRITICAL = "critical"


@dataclass(frozen=True)
class Anomaly:
    """Аномалия: вид, важность и два числа, которые её объясняют."""

    kind: str
    severity: str
    message: str
    actual: float
    threshold: float
    window: str

    def to_payload(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "severity": self.severity,
            "message": self.message,
            "actual": self.actual,
            "threshold": self.threshold,
            "window": self.window,
        }


def _range_bps(candle: Candle) -> Decimal:
    """Размах минутной свечи в базисных пунктах: собственная норма хода цены."""
    if candle.close <= 0:
        return Decimal(0)
    return (candle.high - candle.low) / candle.close * BPS


def _typical_range_bps(candles: Sequence[Candle]) -> float | None:
    window = list(candles)[-WINDOW_CANDLES:]
    ranges = [float(_range_bps(candle)) for candle in window if _range_bps(candle) > 0]
    return median(ranges) if ranges else None


def _returns_bps(candles: Sequence[Candle]) -> list[float]:
    window = list(candles)[-(WINDOW_CANDLES + 1):]
    returns: list[float] = []
    for previous, current in zip(window, window[1:]):
        if previous.close > 0:
            returns.append(float((current.close - previous.close) / previous.close * BPS))
    return returns


def _stdev(values: Sequence[float]) -> float | None:
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return variance**0.5


# START_CONTRACT: spread_skew_anomaly
#   PURPOSE: Заметить спред, который шире обычного минутного хода цены: признак тонкой книги.
#   INPUTS: { book: OrderBookView - стакан, candles: Sequence[Candle] - минутная история }
#   OUTPUTS: { Anomaly | None - аномалия или None, если спред в норме }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: spread_skew_anomaly
def spread_skew_anomaly(book: OrderBookView, candles: Sequence[Candle]) -> Anomaly | None:
    typical = _typical_range_bps(candles)
    if typical is None:
        return None
    spread = float(book.spread_bps)
    threshold = max(SPREAD_MIN_BPS, SPREAD_SKEW_FACTOR * typical)
    if spread < threshold:
        return None
    ratio = spread / typical if typical > 0 else 0.0
    severity = SEVERITY_CRITICAL if spread >= 2 * threshold else SEVERITY_WARNING
    return Anomaly(
        kind="spread_skew",
        severity=severity,
        message=(
            f"Спред {spread:.1f} б.п. — в {ratio:.1f} раза шире обычного хода цены "
            f"{typical:.1f} б.п. за минуту."
        ),
        actual=round(spread, 2),
        threshold=round(threshold, 2),
        window=f"{WINDOW_CANDLES} минутных свечей",
    )


# START_CONTRACT: price_move_anomaly
#   PURPOSE: Заметить нетипичное движение цены за горизонт заявки против собственной истории.
#   INPUTS: { candles: Sequence[Candle] - минутная история, horizon_minutes: int - горизонт заявки }
#   OUTPUTS: { Anomaly | None - аномалия или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: price_move_anomaly
def price_move_anomaly(candles: Sequence[Candle], horizon_minutes: int) -> Anomaly | None:
    sigma = _stdev(_returns_bps(candles))
    window = list(candles)[-(horizon_minutes + 1):]
    if sigma is None or sigma == 0 or len(window) < 2:
        return None
    start, end = window[0].close, window[-1].close
    if start <= 0:
        return None
    move = float((end - start) / start * BPS)
    threshold = PRICE_MOVE_SIGMA * sigma
    if abs(move) < threshold:
        return None
    direction = "вверх" if move > 0 else "вниз"
    return Anomaly(
        kind="price_move",
        severity=SEVERITY_WARNING,
        message=(
            f"Цена ушла {direction} на {abs(move):.1f} б.п. за {horizon_minutes} минут — "
            f"в {abs(move) / sigma:.1f} раза больше обычного разброса {sigma:.1f} б.п."
        ),
        actual=round(move, 2),
        threshold=round(threshold, 2),
        window=f"{horizon_minutes} минут",
    )


# START_CONTRACT: near_event_anomaly
#   PURPOSE: Заметить близкое событие: дивидендную отсечку, купон, оферту в пределах окна.
#   INPUTS: { event_days: int | None - дней до ближайшего события }
#   OUTPUTS: { Anomaly | None - аномалия или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: near_event_anomaly
def near_event_anomaly(event_days: int | None) -> Anomaly | None:
    if event_days is None or event_days < 0 or event_days > EVENT_WINDOW_DAYS:
        return None
    severity = SEVERITY_WARNING if event_days <= 3 else SEVERITY_INFO
    return Anomaly(
        kind="near_event",
        severity=severity,
        message=f"Событие по бумаге через {event_days} дн. — в пределах горизонта проверки.",
        actual=float(event_days),
        threshold=float(EVENT_WINDOW_DAYS),
        window=f"{EVENT_WINDOW_DAYS} календарных дней",
    )


# START_CONTRACT: concentration_anomaly
#   PURPOSE: Заметить концентрацию выше порога: повод объяснить, из чего сложилась доля.
#   INPUTS: { share_after: Decimal, sector_after: Decimal, thresholds: Thresholds }
#   OUTPUTS: { Anomaly | None - аномалия или None }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: concentration_anomaly
def concentration_anomaly(
    share_before: Decimal | None,
    share_after: Decimal | None,
    sector_after: Decimal | None,
    thresholds: Thresholds,
) -> Anomaly | None:
    """Аномалия только если заявка сама переводит долю через порог.

    Доля, которая была выше порога до заявки, — это состояние портфеля, а не событие заявки:
    флаг концентрации о нём уже говорит, и расследовать нечего.
    """
    if share_before is None or share_after is None:
        return None
    before = float(share_before)
    share = float(share_after)
    threshold = float(thresholds.share_warning)
    if not (before < threshold <= share):
        return None
    severity = SEVERITY_CRITICAL if share >= 2 * threshold else SEVERITY_WARNING
    sector_note = (
        f" Доля сектора {float(sector_after):.1f}%."
        if sector_after is not None
        else " Доля сектора не рассчитана."
    )
    return Anomaly(
        kind="concentration",
        severity=severity,
        message=(
            f"Заявка переводит долю бумаги через порог: было {before:.1f}%, станет {share:.1f}% "
            f"при пороге {threshold:.0f}%." + sector_note
        ),
        actual=round(share, 2),
        threshold=round(threshold, 2),
        window="портфель после исполнения",
    )


# START_CONTRACT: detect_anomalies
#   PURPOSE: Собрать все аномалии заявки в одном месте, без оценок и советов.
#   INPUTS: { book: OrderBookView, candles: Sequence[Candle], event_days: int | None,
#             share_before: Decimal | None, share_after: Decimal | None,
#             sector_after: Decimal | None, thresholds: Thresholds, horizon_minutes: int }
#   OUTPUTS: { tuple[Anomaly, ...] - аномалии в устойчивом порядке }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: detect_anomalies
def detect_anomalies(
    book: OrderBookView,
    candles: Iterable[Candle],
    event_days: int | None,
    share_before: Decimal | None,
    share_after: Decimal | None,
    sector_after: Decimal | None,
    thresholds: Thresholds,
    horizon_minutes: int,
) -> tuple[Anomaly, ...]:
    history = list(candles)
    candidates = (
        spread_skew_anomaly(book, history),
        price_move_anomaly(history, horizon_minutes),
        near_event_anomaly(event_days),
        concentration_anomaly(share_before, share_after, sector_after, thresholds),
    )
    return tuple(anomaly for anomaly in candidates if anomaly is not None)


def anomaly_records(anomalies: Iterable[Anomaly]) -> list[Mapping[str, Any]]:
    """Записи для ответа контракта: тот же порядок, что у детектора."""
    return [anomaly.to_payload() for anomaly in anomalies]
