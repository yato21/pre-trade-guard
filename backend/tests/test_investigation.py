"""C-014 T-003: каталог расследования — read-only, без эффектов, не зависит от вида аномалии."""

from __future__ import annotations

import json
from pathlib import Path

from app.llm.catalog import (
    FORBIDDEN_ACTIONS,
    INVESTIGATION_TOOL_NAMES,
    INVESTIGATION_TOOLS,
    MAX_CATALOG_SIZE,
    investigation_declarations,
)

REFERENCE = Path(__file__).resolve().parents[2] / "reference" / "mcp" / "mcp-tools-sandbox.json"


def server_catalog() -> dict[str, dict]:
    tools = json.loads(REFERENCE.read_text(encoding="utf-8"))
    return {tool["name"]: tool for tool in tools}


def test_catalog_size_and_names_are_unique() -> None:
    """Каталог не длиннее предела, имена уникальны и совпадают с объявленным списком."""
    names = [spec.name for spec in INVESTIGATION_TOOLS]

    assert len(names) <= MAX_CATALOG_SIZE
    assert len(set(names)) == len(names)
    assert tuple(names) == INVESTIGATION_TOOL_NAMES


def test_every_tool_exists_on_server_and_is_read_only() -> None:
    """Каждый инструмент есть в серверном каталоге и помечен readOnlyHint: true."""
    catalog = server_catalog()

    for spec in INVESTIGATION_TOOLS:
        assert spec.name in catalog, f"{spec.name} нет в серверном каталоге"
        annotations = catalog[spec.name].get("annotations") or {}
        assert annotations.get("readOnlyHint") is True, f"{spec.name} не помечен read-only"


def test_no_side_effect_names() -> None:
    """Инструментов с побочными действиями в каталоге расследования нет."""
    for spec in INVESTIGATION_TOOLS:
        lowered = spec.name.lower()
        for action in FORBIDDEN_ACTIONS:
            assert action not in lowered, f"{spec.name} содержит действие «{action}»"


def test_declarations_are_usable_by_the_model() -> None:
    """Объявления пригодны для запроса: функция, описание и схема объекта без лишних полей."""
    declarations = investigation_declarations()

    assert len(declarations) == len(INVESTIGATION_TOOLS)
    for declaration in declarations:
        function = declaration["function"]
        assert declaration["type"] == "function"
        assert function["name"]
        assert function["description"]
        parameters = function["parameters"]
        assert parameters["type"] == "object"
        assert parameters["additionalProperties"] is False
        for name in function.get("required", []):
            assert name in parameters["properties"], f"{function['name']}: обязательный аргумент вне схемы"


def test_required_arguments_match_server_schema() -> None:
    """Обязательные аргументы нашего каталога совпадают с серверными для всех инструментов.

    Расхождение означало бы, что модель зовёт инструмент без обязательного поля и получает отказ.
    """
    catalog = server_catalog()

    for spec in INVESTIGATION_TOOLS:
        server_required = set((catalog[spec.name].get("inputSchema") or {}).get("required") or [])
        missing = server_required - set(spec.required)
        assert not missing, f"{spec.name}: не объявлены обязательные аргументы сервера {missing}"
