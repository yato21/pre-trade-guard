"""Общие настройки тестов.

Журнал действий в тестах выключен: без этого каждый прогон дописывал бы события в файл
по умолчанию внутри репозитория. Тесты самого журнала создают приложение со своими настройками
и работают во временном каталоге.
"""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _journal_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Тесты не пишут в рантайм-журнал и не зависят от окружения разработчика."""
    monkeypatch.setenv("JOURNAL_DISABLED", "1")
    monkeypatch.delenv("JOURNAL_PATH", raising=False)
    monkeypatch.delenv("JOURNAL_EXPORT_ENABLED", raising=False)
    os.environ.pop("JOURNAL_PATH", None)
