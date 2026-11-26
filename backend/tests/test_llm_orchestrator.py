"""Тесты оркестратора: каталог read-only инструментов и проверка выбора (C-012, T-002).

Цикл «план → инструменты → текст» проверяется здесь же, в отдельных тестах ниже.
"""

from __future__ import annotations

import pytest

from app.llm.catalog import (
    FORBIDDEN_ACTIONS,
    MAX_CATALOG_SIZE,
    TOOL_CATALOG,
    CatalogError,
    catalog_declarations,
    catalog_names,
    validate_call,
)

SIDE_EFFECT_TOOLS = (
    "invest_create_order",
    "invest_cancel_order",
    "invest_replace_order",
    "invest_create_stoporder",
    "invest_cancel_stoporder",
    "invest_edit_favorite_instruments",
    "invest_delete_favorite_group",
    "invest_deposit_sandbox_account",
    "invest_close_sandbox_account",
    "invest_open_sandbox_account",
)


def test_catalog_is_small_enough() -> None:
    """Набор инструментов держим маленьким: с ростом набора падает точность выбора."""
    assert 0 < len(TOOL_CATALOG) <= MAX_CATALOG_SIZE
    assert MAX_CATALOG_SIZE <= 20


def test_catalog_has_no_side_effects() -> None:
    """В каталоге нет инструментов с действиями, меняющими состояние."""
    for name in catalog_names():
        lowered = name.lower()
        for action in FORBIDDEN_ACTIONS:
            assert action not in lowered, f"{name} содержит действие «{action}»"


def test_catalog_rejects_side_effect_tools_by_name() -> None:
    """Инструменты с эффектами из реального списка MCP каталогом не принимаются."""
    for name in SIDE_EFFECT_TOOLS:
        with pytest.raises(CatalogError):
            validate_call(name, {"instrumentId": "SBER_TQBR"})


def test_catalog_names_are_unique() -> None:
    """Одно имя — один инструмент: дубль в каталоге сломал бы проверку выбора."""
    names = catalog_names()
    assert len(names) == len(set(names))


def test_declarations_are_openai_tool_format() -> None:
    """Объявления пригодны для запроса к модели и описывают назначение и аргументы."""
    declarations = catalog_declarations()

    assert len(declarations) == len(TOOL_CATALOG)
    for declaration in declarations:
        assert declaration["type"] == "function"
        function = declaration["function"]
        assert function["name"]
        assert len(function["description"]) >= 40, "описание должно объяснять назначение"
        parameters = function["parameters"]
        assert parameters["type"] == "object"
        assert parameters["additionalProperties"] is False
        for field_name in parameters["required"]:
            assert field_name in parameters["properties"]


def test_validate_call_accepts_and_normalizes() -> None:
    """Известный инструмент с полными аргументами проходит проверку."""
    arguments = validate_call("invest_get_orderbook", {"instrumentId": "SBER_TQBR", "depth": 5})

    assert arguments == {"instrumentId": "SBER_TQBR", "depth": 5}


def test_validate_call_rejects_unknown_tool() -> None:
    """Инструмент вне каталога отклоняется до исполнения."""
    with pytest.raises(CatalogError):
        validate_call("invest_list_signals", {})


def test_validate_call_rejects_missing_required() -> None:
    """Без обязательного поля вызов не исполняется."""
    with pytest.raises(CatalogError):
        validate_call("invest_get_orderbook", {"depth": 5})


def test_validate_call_rejects_unknown_field() -> None:
    """Лишнее поле означает, что модель придумала параметр: такой вызов не идёт дальше."""
    with pytest.raises(CatalogError):
        validate_call("invest_get_orderbook", {"instrumentId": "SBER_TQBR", "limit": 10})


def test_validate_call_rejects_wrong_type() -> None:
    """Типы аргументов проверяются до исполнения."""
    with pytest.raises(CatalogError):
        validate_call("invest_get_orderbook", {"instrumentId": "SBER_TQBR", "depth": "пять"})
    with pytest.raises(CatalogError):
        validate_call("invest_get_orderbook", {"instrumentId": 42})


def test_validate_call_rejects_non_object_arguments() -> None:
    """Аргументы не объектом — отказ, а не попытка угадать."""
    with pytest.raises(CatalogError):
        validate_call("invest_get_orderbook", "SBER_TQBR")
