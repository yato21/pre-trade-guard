"""T-009: пять флагов и пороги из конфигурации."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.checks.flags import (
    FLAG_ORDER,
    build_flags,
    concentration_flag,
    costs_flag,
    eligibility_flag,
    margin_flag,
    slippage_flag,
)
from app.checks.thresholds import Thresholds

SOURCE = ({"tool": "invest_get_orderbook", "at": "2026-11-17T09:30:00+00:00", "cached": False},)
THRESHOLDS = Thresholds()
FORBIDDEN = ("рекомендуем", "стоит", "лучше купить", "стоит подождать")


def test_slippage_thresholds() -> None:
    assert slippage_flag(Decimal("2.99"), SOURCE, THRESHOLDS).severity == "ok"
    assert slippage_flag(Decimal("3"), SOURCE, THRESHOLDS).severity == "info"
    assert slippage_flag(Decimal("9.99"), SOURCE, THRESHOLDS).severity == "info"
    assert slippage_flag(Decimal("10"), SOURCE, THRESHOLDS).severity == "warning"


def test_concentration_thresholds() -> None:
    assert concentration_flag(Decimal("10"), Decimal("20"), SOURCE, THRESHOLDS).severity == "ok"
    assert concentration_flag(Decimal("15"), Decimal("20"), SOURCE, THRESHOLDS).severity == "info"
    assert concentration_flag(Decimal("25.01"), Decimal("20"), SOURCE, THRESHOLDS).severity == "warning"
    assert concentration_flag(Decimal("10"), Decimal("50.01"), SOURCE, THRESHOLDS).severity == "warning"


def test_missing_sector_is_marked_estimated() -> None:
    flag = concentration_flag(Decimal("10"), None, SOURCE, THRESHOLDS, estimated=True)

    assert flag.estimated is True
    assert "sectorAfter" not in flag.values


def test_margin_without_leverage_does_not_divide_by_zero() -> None:
    flag = margin_flag(None, Decimal("0"), SOURCE, THRESHOLDS)

    assert flag.severity == "ok"
    assert "ГО не требуется" in flag.message
    assert "sufficiency" not in flag.values


def test_margin_thresholds() -> None:
    assert margin_flag(Decimal("1.49"), Decimal("100"), SOURCE, THRESHOLDS).severity == "warning"
    assert margin_flag(Decimal("1.5"), Decimal("100"), SOURCE, THRESHOLDS).severity == "info"
    assert margin_flag(Decimal("2.0"), Decimal("100"), SOURCE, THRESHOLDS).severity == "info"
    assert margin_flag(Decimal("2.01"), Decimal("100"), SOURCE, THRESHOLDS).severity == "ok"


def test_costs_merge_commission_and_slippage() -> None:
    assert costs_flag(Decimal("0.45"), Decimal("4.67"), None, SOURCE, THRESHOLDS).severity == "ok"
    assert costs_flag(Decimal("2"), Decimal("8"), None, SOURCE, THRESHOLDS).severity == "info"
    assert costs_flag(Decimal("5"), Decimal("25"), None, SOURCE, THRESHOLDS).severity == "warning"


def test_costs_event_does_not_raise_costs_severity() -> None:
    """Близкое событие не объявляет издержки высокими: это разные причины.

    Событие приходит отдельной аномалией near_event со своей важностью, а флаг издержек
    отвечает только за сами издержки (исправлено по ревью дизайна).
    """
    flag = costs_flag(Decimal("0.45"), Decimal("1"), 3, SOURCE, THRESHOLDS)

    assert flag.severity == "ok", "издержки низкие — статус издержек не врёт"
    assert flag.values["eventDays"] == 3
    assert "событие" in flag.message.lower()

    # Высокие издержки по-прежнему дают предупреждение, и текст называет порог издержек,
    # а не только событие (требование критерия C-033).
    high = costs_flag(Decimal("5"), Decimal("25"), 3, SOURCE, THRESHOLDS)
    assert high.severity == "warning"
    assert "предупредительного порога" in high.message
    assert "Событие по бумаге" in high.message


def test_eligibility_cases() -> None:
    ok = eligibility_flag(
        status="SECURITY_TRADING_STATUS_NORMAL_TRADING",
        order_type="limit",
        limit_orders=True,
        market_orders=True,
        bestprice_orders=True,
        api_trade_available=True,
        sources=SOURCE,
    )
    unavailable = eligibility_flag(
        status="SECURITY_TRADING_STATUS_NORMAL_TRADING",
        order_type="market",
        limit_orders=True,
        market_orders=False,
        bestprice_orders=True,
        api_trade_available=True,
        sources=SOURCE,
    )
    assert ok.severity == "ok"
    assert unavailable.severity == "warning"
    assert "рыночная" in unavailable.message


def test_thresholds_are_configurable() -> None:
    strict = Thresholds(slippage_warning=Decimal("5"))

    assert slippage_flag(Decimal("6"), SOURCE, strict).severity == "warning"
    assert slippage_flag(Decimal("6"), SOURCE, THRESHOLDS).severity == "info"


def test_all_five_flags_are_ordered_and_have_numbers() -> None:
    flags = build_flags(
        [
            eligibility_flag(
                status="SECURITY_TRADING_STATUS_NORMAL_TRADING",
                order_type="limit",
                limit_orders=True,
                market_orders=True,
                bestprice_orders=True,
                api_trade_available=True,
                sources=SOURCE,
            ),
            costs_flag(Decimal("0.45"), Decimal("4.67"), None, SOURCE, THRESHOLDS),
            margin_flag(Decimal("3.42"), Decimal("4120"), SOURCE, THRESHOLDS),
            concentration_flag(Decimal("7.12"), Decimal("21.43"), SOURCE, THRESHOLDS),
            slippage_flag(Decimal("4.67"), SOURCE, THRESHOLDS),
        ]
    )

    assert [flag.id for flag in flags] == list(FLAG_ORDER)
    for flag in flags:
        assert flag.severity in {"ok", "info", "warning"}
        assert flag.values, f"флаг {flag.id} без чисел"
        assert flag.sources, f"флаг {flag.id} без источников"
        assert flag.message.strip()


def test_messages_avoid_evaluative_wording() -> None:
    flags = [
        slippage_flag(Decimal("12"), SOURCE, THRESHOLDS),
        concentration_flag(Decimal("30"), Decimal("60"), SOURCE, THRESHOLDS),
        margin_flag(Decimal("1.2"), Decimal("100"), SOURCE, THRESHOLDS),
        costs_flag(Decimal("5"), Decimal("40"), 2, SOURCE, THRESHOLDS),
        eligibility_flag(
            status="SECURITY_TRADING_STATUS_DEALER_NORMAL_TRADING",
            order_type="limit",
            limit_orders=True,
            market_orders=True,
            bestprice_orders=True,
            api_trade_available=False,
            sources=SOURCE,
        ),
    ]

    for flag in flags:
        lowered = flag.message.lower()
        for phrase in FORBIDDEN:
            assert phrase not in lowered, f"флаг {flag.id} содержит {phrase!r}"


def test_build_flags_rejects_incomplete_set() -> None:
    with pytest.raises(ValueError, match="Не хватает"):
        build_flags([slippage_flag(Decimal("1"), SOURCE, THRESHOLDS)])


@pytest.mark.parametrize(
    ("share_after", "expected_phrase"),
    [
        ("720.74", "больше портфеля в 7.21 раза"),
        ("39.63", "39.63 процента от стоимости портфеля"),
    ],
)
def test_concentration_wording_matches_the_base(share_after: str, expected_phrase: str) -> None:
    """Формулировка зависит от базы: больше портфеля — «во сколько раз», иначе — проценты."""
    from app.checks.flags import concentration_flag

    flag = concentration_flag(
        share_after=Decimal(share_after),
        sector_after=None,
        sources=({"tool": "invest_get_portfolio", "at": "2026-11-28T16:00:00Z"},),
        thresholds=Thresholds(),
    )

    assert flag.severity == "warning"
    assert expected_phrase in flag.message
    assert flag.values["shareAfter"] == float(share_after), "машинное значение остаётся точным"
    if share_after == "720.74":
        assert "720.74 процента" not in flag.message, "проценты больше 100 не читаются"
    else:
        assert "при пороге 25.00 процентов" in flag.message, "порог читается как «процентов»"


def test_percent_word_matches_russian_rules() -> None:
    """Окончание слова «процент» согласуется с числом, дробные — «процента»."""
    from decimal import Decimal

    from app.checks.flags import percent_word

    assert percent_word(Decimal("1")) == "процент"
    assert percent_word(Decimal("2")) == "процента"
    assert percent_word(Decimal("25")) == "процентов"
    assert percent_word(Decimal("11")) == "процентов"
    assert percent_word(Decimal("22")) == "процента"
    assert percent_word(Decimal("39.63")) == "процента"


def test_unknown_trading_status_is_not_a_prohibition() -> None:
    """Отказ инструмента статуса — это «не проверено», а не запрет торговли."""
    from app.checks.flags import eligibility_flag

    flag = eligibility_flag(
        status=None, order_type="limit", limit_orders=None, market_orders=None,
        bestprice_orders=None, api_trade_available=True,
        sources=({"tool": "invest_get_trading_statuses", "at": "2026-11-28T16:00:00Z"},),
    )

    assert flag.severity == "info", "неизвестность не предупреждение"
    assert "не получен" in flag.message and "не проверена" in flag.message
    assert flag.values.get("statusNormal") is None, "нулей, читаемых как запрет, нет"
    assert flag.values.get("orderTypeAvailable") is None
    assert flag.estimated is True


@pytest.mark.parametrize(
    ("status", "available", "expected"),
    [
        ("SECURITY_TRADING_STATUS_NORMAL_TRADING", True, "ok"),
        ("SECURITY_TRADING_STATUS_DEALER_NORMAL_TRADING", True, "ok"),
        ("SECURITY_TRADING_STATUS_NOT_AVAILABLE_FOR_TRADING", False, "warning"),
    ],
)
def test_eligibility_status_severity(status: str, available: bool, expected: str) -> None:
    """Нормальные статусы (включая дилерский) — ok; явный запрет брокера — warning с нулями."""
    from app.checks.flags import eligibility_flag

    flag = eligibility_flag(
        status=status, order_type="limit", limit_orders=available, market_orders=available,
        bestprice_orders=available, api_trade_available=True,
        sources=({"tool": "invest_get_trading_statuses", "at": "2026-11-28T16:00:00Z"},),
    )

    assert flag.severity == expected, f"{status} должен давать {expected}"
    if expected == "ok":
        assert "не позволяет торговать" not in flag.message
    else:
        assert flag.values["statusNormal"] == 0.0 and flag.values["orderTypeAvailable"] == 0.0
        assert "не позволяет торговать" in flag.message

def test_margin_call_severity_follows_broker_scale() -> None:
    """Severity требования считается по шкале брокера: 1 — новые позиции недоступны, 0 — требование."""
    below = margin_flag(
        Decimal("3.0"),
        Decimal("100"),
        SOURCE,
        THRESHOLDS,
        level_after=Decimal("-0.2"),
        distance_to_call_rub=Decimal("-5000"),
        missing_funds=Decimal("5000"),
        threshold_set=True,
    )
    assert below.severity == "warning"
    assert below.values["missingFundsRub"] == 5000.0
    assert "Требуется внести" in below.message

    tight = margin_flag(Decimal("3.0"), Decimal("100"), SOURCE, THRESHOLDS, level_after=Decimal("0.4"), threshold_set=True)
    assert tight.severity == "info"

    calm = margin_flag(Decimal("3.0"), Decimal("100"), SOURCE, THRESHOLDS, level_after=Decimal("1.2"), threshold_set=True)
    assert calm.severity == "ok"
    assert calm.values["levelAfter"] == 1.2


def test_margin_threshold_not_set_is_reported_not_invented() -> None:
    """Порог не задан — в значениях признак, а не выдуманное расстояние."""
    flag = margin_flag(
        None,
        Decimal("59"),
        SOURCE,
        THRESHOLDS,
        reason="no_margin",
        threshold_set=False,
    )

    assert flag.severity == "ok"
    assert "sufficiency" not in flag.values
    assert flag.values["thresholdNotSet"] == 1.0
    assert "distanceToCallRub" not in flag.values
    assert "начальная маржа счёта нулевая" in flag.message
    assert "Порог требования" in flag.message


def test_margin_distance_is_reported_when_threshold_set() -> None:
    """Когда порог задан, расстояние и доля ликвидной части попадают в значения."""
    flag = margin_flag(
        Decimal("3.0"),
        Decimal("100"),
        SOURCE,
        THRESHOLDS,
        distance_to_call_rub=Decimal("87500"),
        distance_to_call_share=Decimal("0.875"),
        threshold_set=True,
    )

    assert flag.values["distanceToCallRub"] == 87500.0
    assert flag.values["distanceToCallShare"] == 0.875
    assert "thresholdNotSet" not in flag.values
    assert "До требования о внесении средств" in flag.message

def test_margin_without_rate_keeps_threshold_state() -> None:
    """Нет риск-ставки — нет ГО и уровня, но состояние порога и расстояние известны из счёта.

    Раньше отсутствие ставки выдавалось за незаданный порог и расстояние молча терялось
    (блокер ревью C-031).
    """
    flag = margin_flag(
        None,
        None,
        SOURCE,
        THRESHOLDS,
        reason="no_rate",
        distance_to_call_rub=Decimal("90000"),
        distance_to_call_share=Decimal("0.9"),
        threshold_set=True,
    )

    assert flag.severity == "info"
    assert flag.values["distanceToCallRub"] == 90000.0
    assert "thresholdNotSet" not in flag.values
    assert "не задан" not in flag.message
    assert "До требования о внесении средств" in flag.message


def test_margin_call_boundaries_are_exact() -> None:
    """Границы шкалы брокера: ровно 0 — требование, ровно 1 — ещё можно открывать позиции."""
    at_zero = margin_flag(Decimal("3.0"), Decimal("100"), SOURCE, THRESHOLDS, level_after=Decimal("0"), threshold_set=True)
    assert at_zero.severity == "warning"

    at_one = margin_flag(Decimal("3.0"), Decimal("100"), SOURCE, THRESHOLDS, level_after=Decimal("1"), threshold_set=True)
    assert at_one.severity == "ok"


def test_margin_keeps_worst_of_coverage_and_call() -> None:
    """Severity — худшее из оценки покрытия и близости к требованию, ни одна не теряется."""
    coverage_warning = margin_flag(Decimal("1.2"), Decimal("100"), SOURCE, THRESHOLDS, level_after=Decimal("5"), threshold_set=True)
    assert coverage_warning.severity == "warning"

    call_warning = margin_flag(Decimal("9.0"), Decimal("100"), SOURCE, THRESHOLDS, level_after=Decimal("-1"), threshold_set=True)
    assert call_warning.severity == "warning"


def test_margin_level_is_marked_as_estimate() -> None:
    """Уровень приблизительный: он помечен оценкой, чтобы клиент не читал его как факт."""
    flag = margin_flag(Decimal("3.0"), Decimal("100"), SOURCE, THRESHOLDS, level_after=Decimal("1.4"), threshold_set=True)

    assert flag.values["levelEstimated"] == 1.0
