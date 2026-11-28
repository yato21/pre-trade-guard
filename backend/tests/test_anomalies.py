"""C-014 T-001: аномалии заявки — четыре вида, без оценок и советов."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.checks.anomalies import detect_anomalies
from app.checks.thresholds import Thresholds
from app.market.snapshot import Candle, Level, OrderBookView

BASE = datetime(2026, 11, 17, 9, 30, tzinfo=timezone.utc)
THRESHOLDS = Thresholds(share_warning=Decimal(25), sector_warning=Decimal(50))


def candles(count: int = 61, price: str = "100", spread: str = "0.01", spike: int | None = None) -> list[Candle]:
    """Минутные свечи с заданным типичным размахом и необязательным всплеском в конце."""
    step = Decimal(spread)
    result: list[Candle] = []
    current = Decimal(price)
    for index in range(count):
        # Небольшой детерминированный шум: без него разброс нулевой и движение не с чем сравнить.
        noise = Decimal("0.01") if index % 2 else Decimal("-0.01")
        close = current + noise + (Decimal("3") if spike is not None and index >= spike else Decimal(0))
        result.append(
            Candle(
                at=BASE + timedelta(minutes=index),
                open=current,
                high=max(current, close) + step,
                low=min(current, close) - step,
                close=close,
                volume=Decimal("100"),
            )
        )
        current = close
    return result


def book(spread_bps: str) -> OrderBookView:
    return OrderBookView(
        bids=(Level(price=Decimal("99.9"), quantity=Decimal("10")),),
        asks=(Level(price=Decimal("100.1"), quantity=Decimal("10")),),
        best_bid=Decimal("99.9"),
        best_ask=Decimal("100.1"),
        mid=Decimal("100"),
        spread_bps=Decimal(spread_bps),
        limit_up=None,
        limit_down=None,
        orderbook_ts=BASE,
        price_currency="rub",
    )


def test_calm_order_has_no_anomalies() -> None:
    """Спокойная заявка: ни одного повода для расследования."""
    found = detect_anomalies(
        book=book("1.0"), candles=candles(), event_days=None,
        share_before=Decimal(3), share_after=Decimal(5), sector_after=Decimal(10), thresholds=THRESHOLDS, horizon_minutes=5,
    )

    assert found == ()


def test_wide_spread_is_an_anomaly_with_numbers() -> None:
    """Спред шире обычного хода цены: в записи фактические значения, порог и окно."""
    found = detect_anomalies(
        book=book("40"), candles=candles(spread="0.01"), event_days=None,
        share_before=Decimal(3), share_after=Decimal(5), sector_after=Decimal(10), thresholds=THRESHOLDS, horizon_minutes=5,
    )

    kinds = [anomaly.kind for anomaly in found]
    assert kinds == ["spread_skew"]
    anomaly = found[0]
    assert anomaly.actual == pytest.approx(40, abs=0.01)
    assert anomaly.threshold >= float(THRESHOLDS.anomaly_spread_min_bps)
    assert "б.п." in anomaly.message and "спред" in anomaly.message.lower()
    assert anomaly.window.endswith("свечей")


def test_price_jump_is_an_anomaly() -> None:
    """Нетипичное движение цены за горизонт: аномалия с фактическим ходом и порогом."""
    found = detect_anomalies(
        book=book("1.0"), candles=candles(count=61, spread="0.01", spike=55), event_days=None,
        share_before=Decimal(3), share_after=Decimal(5), sector_after=Decimal(10), thresholds=THRESHOLDS, horizon_minutes=10,
    )

    kinds = [anomaly.kind for anomaly in found]
    assert "price_move" in kinds
    anomaly = next(item for item in found if item.kind == "price_move")
    assert abs(anomaly.actual) > anomaly.threshold > 0
    assert anomaly.threshold > 0


def test_near_event_is_an_anomaly_and_far_event_is_not() -> None:
    """Событие в пределах окна — аномалия; за пределами окна — нет."""
    near = detect_anomalies(
        book=book("1.0"), candles=candles(), event_days=2,
        share_before=Decimal(3), share_after=Decimal(5), sector_after=Decimal(10), thresholds=THRESHOLDS, horizon_minutes=5,
    )
    far = detect_anomalies(
        book=book("1.0"), candles=candles(), event_days=THRESHOLDS.anomaly_event_window_days + 5,
        share_before=Decimal(3), share_after=Decimal(5), sector_after=Decimal(10), thresholds=THRESHOLDS, horizon_minutes=5,
    )

    assert [anomaly.kind for anomaly in near] == ["near_event"]
    assert near[0].actual == 2
    assert far == ()


def test_concentration_is_an_anomaly() -> None:
    """Заявка, переводящая долю через порог, — аномалия с долей до и после."""
    found = detect_anomalies(
        book=book("1.0"), candles=candles(), event_days=None,
        share_before=Decimal(20), share_after=Decimal(60), sector_after=Decimal(80), thresholds=THRESHOLDS, horizon_minutes=5,
    )

    assert [anomaly.kind for anomaly in found] == ["concentration"]
    assert found[0].actual == pytest.approx(60)
    assert found[0].threshold == pytest.approx(25)
    assert "было 20" in found[0].message and "станет 60" in found[0].message
    assert "сектора 80" in found[0].message


def test_missing_history_does_not_invent_anomalies() -> None:
    """Нет истории — нет аномалии: детектор не выдумывает отклонение на пустых данных."""
    found = detect_anomalies(
        book=book("40"), candles=[], event_days=None,
        share_before=Decimal(3), share_after=Decimal(5), sector_after=Decimal(10), thresholds=THRESHOLDS, horizon_minutes=5,
    )

    assert found == ()


@pytest.mark.asyncio
async def test_calibration_artifact_has_shape_and_thresholds() -> None:
    """Калибровка на записанных заявках: артефакт с частотой по видам и действующими порогами."""
    from app.tools.bench_latency import fixture_cases
    from app.tools.calibrate_anomalies import DEFAULT_FIXTURES, calibrate

    artifact = await calibrate(fixture_cases(DEFAULT_FIXTURES))

    assert artifact["cases"] == 20
    assert 0 <= artifact["casesWithAnomalies"] <= artifact["cases"]
    assert set(artifact["byKind"]) <= {"spread_skew", "price_move", "near_event", "concentration"}
    assert artifact["thresholds"]["spreadSkewFactor"] == 2.0
    assert all("anomalies" in row for row in artifact["rows"])


# ── C-016: дивиденд как повод ──


def test_dividend_within_window_is_an_anomaly_with_facts() -> None:
    """Дивиденд в окне даёт повод с датами, суммой и доходностью, без прогноза."""
    from datetime import date, timedelta
    from decimal import Decimal as D

    from app.account.snapshot import DividendEvent
    from app.checks.anomalies import dividend_anomaly

    today = date(2026, 11, 28)
    dividend = DividendEvent(
        payment_date=today + timedelta(days=25),
        net=D("535.00"),
        last_buy_date=today + timedelta(days=10),
        record_date=today + timedelta(days=11),
        dividend_yield=D("5.12"),
        currency="rub",
    )

    found = dividend_anomaly(dividend, today, THRESHOLDS)

    assert found is not None
    assert found.kind == "near_event" and found.actual == 10
    assert "Последний день покупки с дивидендом через 10 дн." in found.message
    assert "535.00 ₽ на акцию" in found.message and "5.12%" in found.message
    assert "прогноз" not in found.message.lower()


def test_dividend_outside_window_is_not_an_anomaly() -> None:
    """Дивиденд за окном поводом не считается."""
    from datetime import date, timedelta
    from decimal import Decimal as D

    from app.account.snapshot import DividendEvent
    from app.checks.anomalies import dividend_anomaly

    today = date(2026, 11, 28)
    dividend = DividendEvent(
        payment_date=today + timedelta(days=60),
        net=D("10"),
        last_buy_date=today + timedelta(days=30),
        record_date=today + timedelta(days=31),
    )

    assert dividend_anomaly(dividend, today, THRESHOLDS) is None


def test_dividend_replaces_generic_event_trigger() -> None:
    """Когда есть дивиденд, повод описывает его, а не безымянное событие."""
    from datetime import date, timedelta
    from decimal import Decimal as D

    from app.account.snapshot import DividendEvent

    today = date(2026, 11, 28)
    dividend = DividendEvent(payment_date=today + timedelta(days=9), net=D("12"),
                             last_buy_date=today + timedelta(days=4), record_date=today + timedelta(days=5))

    found = detect_anomalies(
        book=book("1.0"), candles=candles(), event_days=9,
        share_before=Decimal(3), share_after=Decimal(5), sector_after=Decimal(10),
        thresholds=THRESHOLDS, horizon_minutes=5, dividend=dividend, today=today,
    )

    events = [anomaly for anomaly in found if anomaly.kind == "near_event"]
    assert len(events) == 1, "повод должен быть один"
    assert "дивиденд" in events[0].message.lower()
