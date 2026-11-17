"""T-003: контракт /check — JSON Schema, примеры и pydantic-модели.

Валидатор ниже поддерживает только то подмножество JSON Schema, которое использует контракт:
полноценная библиотека jsonschema в technology.xml не заявлена, а тянуть зависимость ради теста
нельзя. Отдельный тест следит, чтобы схема не вышла за пределы поддержанного подмножества.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.api.schemas import FLAG_IDS, CheckRequest, CheckResponse, format_bps, format_money

CONTRACT_DIR = Path(__file__).resolve().parents[1] / "contract"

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


def load(name: str) -> Any:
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


def validate(instance: Any, schema: Any, root: dict[str, Any], path: str = "$") -> list[str]:
    if schema is True:
        return []
    if schema is False:
        return [f"{path}: значение запрещено схемой"]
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


def assert_valid(instance: Any, schema: dict[str, Any]) -> None:
    errors = validate(instance, schema, schema)
    assert not errors, "пример не проходит схему:\n" + "\n".join(errors)


def _keywords(schema: Any) -> set[str]:
    found: set[str] = set()
    if not isinstance(schema, dict):
        return found
    for key, value in schema.items():
        if key in ("properties", "$defs"):
            for sub_schema in value.values():
                found |= _keywords(sub_schema)
        elif isinstance(value, dict):
            found.add(key)
            found |= _keywords(value)
        elif isinstance(value, list):
            found.add(key)
            for sub_schema in value:
                found |= _keywords(sub_schema)
        else:
            found.add(key)
    return found


def request_payload() -> dict[str, Any]:
    return load("examples/check-request.json")


def test_schema_stays_within_supported_keywords() -> None:
    used = _keywords(load("check.schema.json"))

    assert used <= SUPPORTED_KEYWORDS, f"схема использует неподдержанные ключевые слова: {used - SUPPORTED_KEYWORDS}"


def test_request_example_matches_schema() -> None:
    assert_valid(request_payload(), load("check.schema.json"))


def test_response_example_matches_schema() -> None:
    assert_valid(load("examples/check-response.json"), load("check.schema.json"))


def test_response_example_has_all_five_flags() -> None:
    response = load("examples/check-response.json")

    assert [flag["id"] for flag in response["flags"]] == list(FLAG_IDS)
    for flag in response["flags"]:
        assert flag["values"], f"флаг {flag['id']} без чисел"
        assert flag["sources"], f"флаг {flag['id']} без источников"


def test_request_example_parses_into_model() -> None:
    request = CheckRequest.model_validate(request_payload())

    assert request.account_id == "sandbox-account"
    assert request.order_type == "limit"
    assert request.price == "300.10"
    assert request.depth == 50
    assert request.horizon_minutes == 5


def test_response_example_parses_into_model() -> None:
    response = CheckResponse.model_validate(load("examples/check-response.json"))

    assert response.contract_version == 1
    assert [flag.id for flag in response.flags] == list(FLAG_IDS)
    assert response.execution.is_.total_bps == pytest.approx(9.12)
    assert response.alternative is not None
    assert response.alternative.expected_fill_probability == pytest.approx(0.62)


def test_numeric_price_is_rejected() -> None:
    payload = request_payload()
    payload["price"] = 300.1

    with pytest.raises(ValidationError):
        CheckRequest.model_validate(payload)


def test_zero_quantity_is_rejected() -> None:
    payload = request_payload()
    payload["quantity"] = 0

    with pytest.raises(ValidationError):
        CheckRequest.model_validate(payload)


def test_market_order_with_price_is_rejected() -> None:
    payload = request_payload()
    payload["orderType"] = "market"

    with pytest.raises(ValidationError, match="price запрещена"):
        CheckRequest.model_validate(payload)


def test_limit_order_without_price_is_rejected() -> None:
    payload = request_payload()
    payload.pop("price")

    with pytest.raises(ValidationError, match="price обязательна"):
        CheckRequest.model_validate(payload)

    # Схема обязана отклонять ту же заявку: контракт и модель не расходятся.
    assert validate(payload, load("check.schema.json"), load("check.schema.json"))


def test_two_identification_methods_are_rejected() -> None:
    payload = request_payload()
    payload["instrument"] = {
        "ticker": "SBER",
        "classCode": "TQBR",
        "instrumentUid": "e6123145-9665-43e0-8413-cd61b8aa9b13",
    }

    with pytest.raises(ValidationError, match="instrument"):
        CheckRequest.model_validate(payload)


def test_unknown_field_is_rejected() -> None:
    payload = request_payload()
    payload["strategy"] = "aggressive"

    with pytest.raises(ValidationError):
        CheckRequest.model_validate(payload)


def test_depth_and_horizon_bounds() -> None:
    payload = request_payload()
    payload["depth"] = 51
    with pytest.raises(ValidationError):
        CheckRequest.model_validate(payload)

    payload = request_payload()
    payload["horizonMinutes"] = 61
    with pytest.raises(ValidationError):
        CheckRequest.model_validate(payload)


def test_models_and_schema_agree_on_required_fields() -> None:
    schema = load("check.schema.json")

    for model, definition in ((CheckRequest, "CheckRequest"), (CheckResponse, "CheckResponse")):
        required_in_model = set(model.model_json_schema(by_alias=True)["required"])
        required_in_schema = set(schema["$defs"][definition]["required"])
        assert required_in_model == required_in_schema, definition


def test_money_and_bps_formatting() -> None:
    assert format_money(Decimal("300.1000")) == "300.1"
    assert format_money(Decimal("0.12345")) == "0.1235"
    assert format_money(Decimal("27.37")) == "27.37"
    assert format_bps(Decimal("9.126")) == pytest.approx(9.13)
