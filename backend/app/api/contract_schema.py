# START_MODULE_CONTRACT
#   PURPOSE: Проверять ответ /check схемой backend/contract/check.schema.json до отправки клиенту.
#   SCOPE: Мини-валидатор подмножества JSON Schema 2020-12, которое использует контракт, и загрузка схемы.
#           Полноценная библиотека jsonschema в technology.xml не заявлена, поэтому поддержано ровно нужное.
#   DEPENDS: none
#   LINKS: M-CHECK-API, V-M-CHECK-API
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   CONTRACT_DIR - каталог контракта
#   SUPPORTED_KEYWORDS - ключевые слова схемы, которые понимает валидатор
#   load_schema - загрузить схему контракта
#   validate - провалидировать значение и вернуть список ошибок
#   validate_or_raise - провалидировать и бросить ContractViolation
#   ContractViolation - ответ не соответствует схеме
# END_MODULE_MAP
"""Валидация контракта без внешних зависимостей.

Схема использует ограниченный набор ключевых слов; отдельный тест следит, чтобы она не вышла
за пределы поддержанного подмножества. Расхождение модели и схемы должно падать в тесте,
а не уходить клиенту.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import BACKEND_ROOT

CONTRACT_DIR = BACKEND_ROOT / "contract"

SUPPORTED_KEYWORDS = {
    "$schema",
    "$id",
    "title",
    "description",
    "$defs",
    "$ref",
    "oneOf",
    "anyOf",
    "allOf",
    "not",
    "if",
    "then",
    "else",
    "type",
    "enum",
    "const",
    "pattern",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "required",
    "properties",
    "additionalProperties",
    "items",
    "minItems",
    "maxItems",
    "contains",
    "default",
}


class ContractViolation(RuntimeError):
    """Ответ перестал соответствовать объявленной схеме."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors[:5]))
        self.errors = errors


def load_schema(name: str = "check.schema.json") -> dict[str, Any]:
    return json.loads((CONTRACT_DIR / name).read_text(encoding="utf-8"))


def _type_matches(value: Any, name: str) -> bool:
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    raise AssertionError(f"неизвестный тип в схеме: {name}")


def _resolve_ref(root: dict[str, Any], ref: str) -> dict[str, Any]:
    assert ref.startswith("#/"), f"поддержаны только локальные ссылки, получено {ref}"
    node: Any = root
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def validate(instance: Any, schema: Any, root: dict[str, Any] | None = None, path: str = "$") -> list[str]:
    if schema is True:
        return []
    if schema is False:
        return [f"{path}: значение запрещено схемой"]
    root = root if root is not None else schema
    errors: list[str] = []

    if "$ref" in schema:
        errors += validate(instance, _resolve_ref(root, schema["$ref"]), root, path)

    declared = schema.get("type")
    if declared is not None:
        names = declared if isinstance(declared, list) else [declared]
        if not any(_type_matches(instance, name) for name in names):
            return errors + [f"{path}: ожидался тип {declared}, получено {type(instance).__name__}"]

    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: ожидалось {schema['const']!r}, получено {instance!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: {instance!r} не входит в {schema['enum']}")

    if isinstance(instance, str):
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            errors.append(f"{path}: {instance!r} не подходит под шаблон {schema['pattern']}")
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: короче {schema['minLength']} символов")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append(f"{path}: длиннее {schema['maxLength']} символов")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: меньше {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: больше {schema['maximum']}")

    if isinstance(instance, dict):
        for name in schema.get("required", []):
            if name not in instance:
                errors.append(f"{path}: нет обязательного поля {name}")
        properties = schema.get("properties", {})
        for name, value in instance.items():
            if name in properties:
                errors += validate(value, properties[name], root, f"{path}.{name}")
                continue
            extra = schema.get("additionalProperties", True)
            if extra is False:
                errors.append(f"{path}: лишнее поле {name}")
            elif isinstance(extra, dict):
                errors += validate(value, extra, root, f"{path}.{name}")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: элементов меньше {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: элементов больше {schema['maxItems']}")
        items = schema.get("items")
        if isinstance(items, dict):
            for index, value in enumerate(instance):
                errors += validate(value, items, root, f"{path}[{index}]")
        if "contains" in schema and not any(
            not validate(value, schema["contains"], root, path) for value in instance
        ):
            errors.append(f"{path}: нет элемента, удовлетворяющего contains")

    if "allOf" in schema:
        for sub_schema in schema["allOf"]:
            errors += validate(instance, sub_schema, root, path)

    if "anyOf" in schema and all(
        validate(instance, sub_schema, root, path) for sub_schema in schema["anyOf"]
    ):
        errors.append(f"{path}: не подошёл ни один вариант anyOf")

    if "oneOf" in schema:
        matched = sum(1 for sub_schema in schema["oneOf"] if not validate(instance, sub_schema, root, path))
        if matched != 1:
            errors.append(f"{path}: oneOf совпал {matched} раз вместо одного")

    if "not" in schema and not validate(instance, schema["not"], root, path):
        errors.append(f"{path}: значение запрещено условием not")

    if "if" in schema:
        if not validate(instance, schema["if"], root, path):
            errors += validate(instance, schema.get("then", True), root, path)
        else:
            errors += validate(instance, schema.get("else", True), root, path)

    return errors


# START_CONTRACT: validate_or_raise
#   PURPOSE: Провалидировать ответ схемой и не отдавать клиенту расходящийся контракт.
#   INPUTS: { payload: dict - ответ по контракту, schema: dict | None - схема, по умолчанию из репозитория }
#   OUTPUTS: { None - ответ валиден }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: validate_or_raise
def validate_or_raise(payload: dict[str, Any], schema: dict[str, Any] | None = None) -> None:
    resolved = schema if schema is not None else load_schema()
    errors = validate(payload, resolved)
    if errors:
        raise ContractViolation(errors)
