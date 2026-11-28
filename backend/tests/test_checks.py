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


def test_costs_event_within_horizon_forces_warning() -> None:
    flag = costs_flag(Decimal("0.45"), Decimal("1"), 3, SOURCE, THRESHOLDS)

    assert flag.severity == "warning"
    assert flag.values["eventDays"] == 3
    assert "событие" in flag.message.lower()


def test_eligibility_cases() -> None:
    ok = eligibility_flag(
        status="SECURITY_TRADING_STATUS_NORMAL_TRADING",
        order_type="limit",
        limit_orders=True,
        market_orders=True,
        bestprice_orders=True,
        api_trade_available=True,
        sources=SOURCE,
        thresholds=THRESHOLDS,
    )
    unavailable = eligibility_flag(
        status="SECURITY_TRADING_STATUS_NORMAL_TRADING",
        order_type="market",
        limit_orders=True,
        market_orders=False,
        bestprice_orders=True,
        api_trade_available=True,
        sources=SOURCE,
        thresholds=THRESHOLDS,
    )
    no_status = eligibility_flag(
        status=None,
        order_type="limit",
        limit_orders=None,
        market_orders=None,
        bestprice_orders=None,
        api_trade_available=True,
        sources=SOURCE,
        thresholds=THRESHOLDS,
    )

    assert ok.severity == "ok"
    assert unavailable.severity == "warning"
    assert "рыночная" in unavailable.message
    # C-020: отказ инструмента статуса — это «не проверено», а не запрет торговли.
    assert no_status.severity == "info"
    assert "не получен" in no_status.message
    assert no_status.values.get("statusNormal") is None
    assert no_status.estimated is True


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
                thresholds=THRESHOLDS,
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
            thresholds=THRESHOLDS,
        ),
    ]

    for flag in flags:
        lowered = flag.message.lower()
        for phrase in FORBIDDEN:
            assert phrase not in lowered, f"флаг {flag.id} содержит {phrase!r}"


def test_build_flags_rejects_incomplete_set() -> None:
    with pytest.raises(ValueError, match="Не хватает"):
        build_flags([slippage_flag(Decimal("1"), SOURCE, THRESHOLDS)])


def test_concentration_over_full_portfolio_is_worded_as_multiple() -> None:
    """Заявка больше портфеля: говорим «во сколько раз», а не «721 процент»."""
    from app.checks.flags import concentration_flag
    from app.checks.thresholds import Thresholds

    flag = concentration_flag(
        share_after=Decimal("720.74"),
        sector_after=None,
        sources=({"tool": "invest_get_portfolio", "at": "2026-11-28T16:00:00Z"},),
        thresholds=Thresholds(),
    )

    assert flag.severity == "warning"
    assert "больше ликвидной части портфеля в 7.21 раза" in flag.message
    assert "720.74 процента" not in flag.message
    assert flag.values["shareAfter"] == 720.74, "машинное значение остаётся точным"


def test_concentration_within_portfolio_keeps_percent_wording() -> None:
    """Обычный случай остаётся в процентах, но с указанием базы расчёта."""
    from app.checks.flags import concentration_flag
    from app.checks.thresholds import Thresholds

    flag = concentration_flag(
        share_after=Decimal("39.63"),
        sector_after=None,
        sources=({"tool": "invest_get_portfolio", "at": "2026-11-28T16:00:00Z"},),
        thresholds=Thresholds(),
    )

    assert "39.63 процента от ликвидной части портфеля" in flag.message


def test_dealer_normal_trading_is_normal() -> None:
    """Дилерский нормальный статус — это нормальные торги: песочница отдаёт его и по ликвидным бумагам."""
    from app.checks.flags import eligibility_flag
    from app.checks.thresholds import Thresholds

    for status in ("SECURITY_TRADING_STATUS_NORMAL_TRADING", "SECURITY_TRADING_STATUS_DEALER_NORMAL_TRADING"):
        flag = eligibility_flag(
            status=status, order_type="limit", limit_orders=True, market_orders=True,
            bestprice_orders=True, api_trade_available=True,
            sources=({"tool": "invest_get_trading_statuses", "at": "2026-11-28T16:00:00Z"},),
            thresholds=Thresholds(),
        )
        assert flag.severity == "ok", f"{status} должен считаться нормальным"
        assert "не позволяет торговать" not in flag.message


def test_unavailable_status_warns() -> None:
    """Иной статус остаётся предупреждением: гадать о доступности торгов нельзя."""
    from app.checks.flags import eligibility_flag
    from app.checks.thresholds import Thresholds

    flag = eligibility_flag(
        status="SECURITY_TRADING_STATUS_NOT_AVAILABLE_FOR_TRADING", order_type="limit",
        limit_orders=False, market_orders=False, bestprice_orders=False, api_trade_available=True,
        sources=({"tool": "invest_get_trading_statuses", "at": "2026-11-28T16:00:00Z"},),
        thresholds=Thresholds(),
    )

    assert flag.severity == "warning"
    assert "не позволяет торговать" in flag.message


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


def test_concentration_threshold_wording_is_correct() -> None:
    """Порог 25 читается как «25 процентов», а не «25 процента»."""
    from app.checks.flags import concentration_flag
    from app.checks.thresholds import Thresholds

    flag = concentration_flag(
        share_after=Decimal("39.63"), sector_after=None,
        sources=({"tool": "invest_get_portfolio", "at": "2026-11-28T16:00:00Z"},),
        thresholds=Thresholds(),
    )

    assert "при пороге 25.00 процентов" in flag.message, flag.message


def test_unknown_trading_status_is_not_a_prohibition() -> None:
    """Отказ инструмента статуса — это «не проверено», а не запрет торговли."""
    from app.checks.flags import eligibility_flag
    from app.checks.thresholds import Thresholds

    flag = eligibility_flag(
        status=None, order_type="limit", limit_orders=None, market_orders=None,
        bestprice_orders=None, api_trade_available=True,
        sources=({"tool": "invest_get_trading_statuses", "at": "2026-11-28T16:00:00Z"},),
        thresholds=Thresholds(),
    )

    assert flag.severity == "info", "неизвестность не предупреждение"
    assert "не получен" in flag.message and "не проверена" in flag.message
    assert flag.values.get("statusNormal") is None, "нулей, читаемых как запрет, нет"
    assert flag.values.get("orderTypeAvailable") is None
    assert flag.estimated is True


def test_explicit_prohibition_still_warns() -> None:
    """Явный запрет брокера остаётся предупреждением с нулевыми значениями."""
    from app.checks.flags import eligibility_flag
    from app.checks.thresholds import Thresholds

    flag = eligibility_flag(
        status="SECURITY_TRADING_STATUS_NOT_AVAILABLE_FOR_TRADING", order_type="limit",
        limit_orders=False, market_orders=False, bestprice_orders=False, api_trade_available=True,
        sources=({"tool": "invest_get_trading_statuses", "at": "2026-11-28T16:00:00Z"},),
        thresholds=Thresholds(),
    )

    assert flag.severity == "warning"
    assert flag.values["statusNormal"] == 0.0 and flag.values["orderTypeAvailable"] == 0.0
    assert "не позволяет торговать" in flag.message
