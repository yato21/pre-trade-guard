"""C-008: настройки журнала и CORS — разбор окружения без токена песочницы."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import (
    DEFAULT_JOURNAL_KEEP_FILES,
    DEFAULT_JOURNAL_MAX_BYTES,
    ConfigError,
    Settings,
    journal_settings_from_env,
    parse_cors_origins,
)


def test_journal_defaults_are_safe() -> None:
    """По умолчанию журнал включён, выгрузка выключена, размеры ограничены."""
    journal = journal_settings_from_env({})

    assert journal.enabled is True
    assert journal.export_enabled is False, "историю действий не раздаём без явного согласия"
    assert journal.max_bytes == DEFAULT_JOURNAL_MAX_BYTES
    assert journal.keep_files == DEFAULT_JOURNAL_KEEP_FILES


def test_journal_settings_read_from_env(tmp_path: Path) -> None:
    """Путь, выключение и выгрузка читаются из окружения."""
    journal = journal_settings_from_env({
        "JOURNAL_PATH": str(tmp_path / "j.jsonl"),
        "JOURNAL_DISABLED": "1",
        "JOURNAL_EXPORT_ENABLED": "true",
        "JOURNAL_MAX_BYTES": "1024",
        "JOURNAL_KEEP_FILES": "2",
    })

    assert journal.path == tmp_path / "j.jsonl"
    assert journal.enabled is False and journal.export_enabled is True
    assert journal.max_bytes == 1024 and journal.keep_files == 2


def test_journal_settings_do_not_need_sandbox_token() -> None:
    """Настройки журнала собираются без токена: журнал не зависит от песочницы."""
    journal = journal_settings_from_env({"JOURNAL_PATH": "/tmp/only-journal.jsonl"})

    assert journal.path == Path("/tmp/only-journal.jsonl")
    with pytest.raises(ConfigError):
        Settings.from_env({}, env_file=None)


def test_journal_settings_reject_bad_numbers() -> None:
    """Опечатка в числовой настройке — понятная ошибка, а не молчаливый ноль."""
    with pytest.raises(ConfigError):
        journal_settings_from_env({"JOURNAL_MAX_BYTES": "много"})


def test_settings_include_journal_and_cors_fields() -> None:
    """Общие настройки отдают те же значения журнала и список origin."""
    settings = Settings.from_env({
        "SANDBOX_TOKEN": "t",
        "JOURNAL_DISABLED": "1",
        "CORS_ORIGINS": "http://localhost:5173, http://127.0.0.1:5173",
    })

    assert settings.journal_enabled is False
    assert settings.cors_origins == ("http://localhost:5173", "http://127.0.0.1:5173")


def test_parse_cors_origins_handles_empty_and_spaces() -> None:
    """Пустой список — это выключенный CORS, а не пустая строка в заголовке."""
    assert parse_cors_origins(None) == ()
    assert parse_cors_origins("") == ()
    assert parse_cors_origins(" http://a , ,http://b ") == ("http://a", "http://b")


def test_instruments_budget_needs_a_search_reserve() -> None:
    """Доля поиска строго меньше общего окна: иначе конфиг оставит проверку без резерва."""
    settings = Settings.from_env({
        "SANDBOX_TOKEN": "t",
        "TINVEST_INSTRUMENTS_PER_MINUTE": "10",
        "TINVEST_INSTRUMENTS_SEARCH_PER_MINUTE": "4",
    })
    assert (settings.instruments_per_minute, settings.instruments_search_per_minute) == (10, 4)

    with pytest.raises(ConfigError):
        Settings.from_env({
            "SANDBOX_TOKEN": "t",
            "TINVEST_INSTRUMENTS_PER_MINUTE": "10",
            "TINVEST_INSTRUMENTS_SEARCH_PER_MINUTE": "10",
        })
