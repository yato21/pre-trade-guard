"""T-001: бюджет сервиса инструментов — доли проверки и поиска, окно, отказ с задержкой."""

from __future__ import annotations

import pytest

from app.mcp.budget import (
    CHECK,
    DEFAULT_INSTRUMENTS_PER_MINUTE,
    DEFAULT_SEARCH_PER_MINUTE,
    SEARCH,
    WINDOW_SECONDS,
    InstrumentsBudget,
    InstrumentsBudgetExhausted,
)


class Clock:
    """Ручные часы: окно бюджета проверяется сдвигом времени, а не ожиданием."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_defaults_below_broker_limit() -> None:
    """Паспортный лимит брокера — 100 REST-запросов в минуту; наши значения ниже и с запасом."""
    assert DEFAULT_INSTRUMENTS_PER_MINUTE < 100
    assert DEFAULT_SEARCH_PER_MINUTE < DEFAULT_INSTRUMENTS_PER_MINUTE


def test_search_spends_its_share_only() -> None:
    clock = Clock()
    budget = InstrumentsBudget(per_minute=5, search_per_minute=2, clock=clock)

    budget.spend(SEARCH)
    budget.spend(SEARCH)
    assert budget.remaining(SEARCH) == 0

    with pytest.raises(InstrumentsBudgetExhausted) as error:
        budget.spend(SEARCH)
    assert error.value.scope == SEARCH
    assert 1 <= error.value.retry_after <= int(WINDOW_SECONDS)

    # Проверке по-прежнему есть куда потратить бюджет: поиск не занимает окно целиком.
    assert budget.remaining(CHECK) == 3
    for _ in range(3):
        budget.spend(CHECK)
    assert budget.remaining(CHECK) == 0


def test_check_is_not_refused_while_search_share_left() -> None:
    budget = InstrumentsBudget(per_minute=4, search_per_minute=1)
    budget.spend(SEARCH)
    for _ in range(3):
        budget.spend(CHECK)  # 3 + 1 = 4, ровно предел
    with pytest.raises(InstrumentsBudgetExhausted) as error:
        budget.spend(CHECK)
    assert error.value.scope == CHECK


def test_search_never_takes_the_check_reserve() -> None:
    """Доля поиска строго меньше окна: 30 поисков из 90 оставляют проверке 60 запросов."""
    budget = InstrumentsBudget(per_minute=90, search_per_minute=30)
    for _ in range(30):
        budget.spend(SEARCH)

    assert budget.remaining(CHECK) == 60

    with pytest.raises(InstrumentsBudgetExhausted) as error:
        budget.spend(SEARCH)
    assert error.value.scope == SEARCH
    assert budget.remaining(CHECK) == 60, "поиск не может вытеснить резерв проверки"

    for _ in range(60):
        budget.spend(CHECK)
    assert budget.remaining(CHECK) == 0


def test_search_share_must_be_strictly_less_than_window() -> None:
    """Конфиг `search == total` запрещён: он оставляет проверку без резерва."""
    with pytest.raises(ValueError):
        InstrumentsBudget(per_minute=3, search_per_minute=3)

    with pytest.raises(ValueError):
        InstrumentsBudget(per_minute=3, search_per_minute=4)


def test_window_frees_budget_after_a_minute() -> None:
    clock = Clock()
    budget = InstrumentsBudget(per_minute=2, search_per_minute=1, clock=clock)
    budget.spend(SEARCH)
    with pytest.raises(InstrumentsBudgetExhausted):
        budget.spend(SEARCH)

    clock.advance(WINDOW_SECONDS - 1)
    with pytest.raises(InstrumentsBudgetExhausted):
        budget.spend(SEARCH)

    clock.advance(1)
    budget.spend(SEARCH)  # окно сдвинулось, доля поиска снова доступна
    assert budget.remaining(SEARCH) == 0


def test_retry_after_follows_the_window() -> None:
    clock = Clock()
    budget = InstrumentsBudget(per_minute=2, search_per_minute=1, clock=clock)
    budget.spend(SEARCH)
    clock.advance(50)
    with pytest.raises(InstrumentsBudgetExhausted) as error:
        budget.spend(SEARCH)
    # до освобождения окна осталось 10 секунд
    assert error.value.retry_after == 10


def test_invalid_settings_are_rejected() -> None:
    with pytest.raises(ValueError):
        InstrumentsBudget(per_minute=0)
    with pytest.raises(ValueError):
        InstrumentsBudget(per_minute=5, search_per_minute=6)
    with pytest.raises(ValueError):
        InstrumentsBudget(per_minute=5, search_per_minute=5)


def test_unknown_priority_is_treated_as_check() -> None:
    """Неизвестный приоритет не должен открывать поиску полный бюджет."""
    budget = InstrumentsBudget(per_minute=2, search_per_minute=1)
    budget.spend("нечто")
    budget.spend("нечто")
    with pytest.raises(InstrumentsBudgetExhausted):
        budget.spend("нечто")
