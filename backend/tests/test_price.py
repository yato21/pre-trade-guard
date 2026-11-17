"""T-002: единая проверка цены лимита."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.execution.price import PriceError, validate_limit_price


def test_valid_price_is_normalized() -> None:
    assert validate_limit_price(
        "300.15", tick_size="0.01", limit_up="320", limit_down="280"
    ) == Decimal("300.15")


def test_non_positive_price_is_rejected() -> None:
    for price in ("0", "-1", "0.00"):
        with pytest.raises(PriceError, match="положительной"):
            validate_limit_price(price, tick_size="0.01", limit_up=None, limit_down=None)


def test_price_must_match_tick() -> None:
    with pytest.raises(PriceError, match="кратна"):
        validate_limit_price("300.105", tick_size="0.01", limit_up=None, limit_down=None)


def test_price_outside_corridor_is_rejected() -> None:
    with pytest.raises(PriceError, match="верхней"):
        validate_limit_price("1000", tick_size="0.01", limit_up="98.2", limit_down="76.35")
    with pytest.raises(PriceError, match="нижней"):
        validate_limit_price("70", tick_size="0.01", limit_up="98.2", limit_down="76.35")


def test_missing_bounds_does_not_invent_a_corridor() -> None:
    assert validate_limit_price("1000", tick_size=None, limit_up=None, limit_down=None) == Decimal("1000")
