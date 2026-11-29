"""T-003: контракт /check — JSON Schema, примеры и pydantic-модели.

Валидатор схемы живёт в app.api.contract_schema: он же проверяет каждый ответ /check перед отправкой.
Отдельный тест следит, чтобы схема не вышла за пределы поддержанного подмножества ключевых слов.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from app.api.contract_schema import CONTRACT_DIR, SUPPORTED_KEYWORDS, validate
from app.api.schemas import FLAG_IDS, CheckRequest, CheckResponse, format_bps, format_money


def load(name: str) -> Any:
    return json.loads((CONTRACT_DIR / name).read_text(encoding="utf-8"))


def assert_valid(instance: Any, schema: dict[str, Any]) -> None:
    errors = validate(instance, schema)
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
    assert response.alternative is not None
    assert response.alternative.expected_fill_probability == pytest.approx(0.62)

    # C-020: пример проверяется свойствами, а не запомненным числом, — так ошибка базы
    # издержек (размер лота) больше не сможет в нём закрепиться.
    is_ = response.execution.is_
    components = (
        is_.delay_bps + is_.impact_bps + is_.opportunity_bps + is_.fees_bps + is_.timing_bps
    )
    assert components == pytest.approx(is_.total_bps, abs=0.01), "сумма компонент равна итогу"

    from decimal import Decimal

    notional = (
        Decimal(str(response.order.quantity))
        * Decimal(str(response.instrument.lot_size))
        * Decimal(str(response.book.mid))
    )
    # Базисные пункты в контракте округлены до сотых, поэтому допуск растёт с номиналом.
    tolerance = Decimal("0.01") + notional * Decimal("0.0000005")
    assert Decimal(str(is_.total_rub)) == pytest.approx(
        Decimal(str(is_.total_bps)) / Decimal(10000) * notional, abs=tolerance
    )

    assert response.alternative.delta_vs_as_is_bps == pytest.approx(
        response.execution.as_is.slippage_bps - response.alternative.expected_cost_bps, abs=0.01
    ), "выгода альтернативы считается от проскальзывания как есть"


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


def test_investigation_example_matches_schema() -> None:
    """Пример ответа расследования валиден и проходит отдельную ветку oneOf."""
    example = load("examples/investigation-response.json")
    schema = load("check.schema.json")

    assert_valid(example, schema)
    assert_valid(example, {"$ref": "#/$defs/InvestigationResponse", "$defs": schema["$defs"]})


def test_flag_message_is_optional() -> None:
    """Текст флага необязателен: внешний клиент может строить свою формулировку."""
    schema = load("check.schema.json")
    example = load("examples/check-response.json")

    for flag in example["flags"]:
        flag["message"] = None
    validate(example, {"$ref": "#/$defs/CheckResponse", "$defs": schema["$defs"]})

    assert "message" not in schema["$defs"]["Flag"]["required"], "текст не в списке обязательных"
    message_type = schema["$defs"]["Flag"]["properties"]["message"]["type"]
    assert message_type == ["string", "null"]


# ── C-019: контракт журнала действий ──


def test_journal_schema_stays_within_supported_keywords() -> None:
    """Схема журнала укладывается в поддерживаемое подмножество ключевых слов."""
    used = _keywords(load("journal.schema.json"))

    assert used <= SUPPORTED_KEYWORDS, f"схема использует неподдержанные ключевые слова: {used - SUPPORTED_KEYWORDS}"


def test_journal_examples_match_schema() -> None:
    """Примеры ответа журнала и сводки проходят схему."""
    schema = load("journal.schema.json")

    assert_valid(load("examples/journal-event.json"), schema)
    assert_valid(load("examples/journal-summary.json"), schema)


def test_journal_schema_rejects_broken_summary() -> None:
    """Схема ловит расхождение: сводка без целостности и с чужой долей не проходит."""
    schema = load("journal.schema.json")
    summary = load("examples/journal-summary.json")
    summary["changeShare"] = 140
    del summary["integrity"]

    errors = validate(summary, schema)

    assert errors, "схема обязана заметить расхождение"


# ── C-020: коды ошибок совпадают с моделью ──


def test_error_codes_match_schema_enum() -> None:
    """Все коды, которые сервис отдаёт, есть в схеме: иначе клиент не разберёт ответ."""
    from app.api.schemas import ErrorCode
    from app.service.errors import STATUS_BY_CODE

    
    declared = set(get_args(ErrorCode))
    in_schema = set(load("check.schema.json")["$defs"]["ErrorCode"]["enum"])

    assert set(STATUS_BY_CODE) == declared, "коды ошибок и модель разошлись"
    assert declared <= in_schema, f"в схеме нет кодов: {sorted(declared - in_schema)}"


def test_error_envelope_example_matches_schema() -> None:
    """Пример конверта ошибки валиден по схеме."""
    assert_valid(load("examples/error-envelope.json"), load("check.schema.json"))


# ── C-024: контракт каталога инструментов ──


def instruments_item() -> dict[str, Any]:
    return {
        "ticker": "SBER",
        "classCode": "TQBR",
        "instrumentUid": "uid-sber",
        "name": "Сбербанк",
        "kind": "share",
        "lotSize": 10,
        "currency": "rub",
        "forQualInvestor": False,
        "weekend": False,
    }


def test_instruments_schema_stays_within_supported_keywords() -> None:
    """Схема каталога укладывается в то же поддерживаемое подмножество ключевых слов."""
    used = _keywords(load("instruments.schema.json"))

    assert used <= SUPPORTED_KEYWORDS, f"схема использует неподдержанные ключевые слова: {used - SUPPORTED_KEYWORDS}"


async def test_instruments_responses_from_service_match_schema() -> None:
    """Схема проверяет реальные ответы сервиса, собранные из записанных ответов MCP."""
    from app.api.routes import instrument_card_payload, instrument_summary_payload
    from app.instruments.service import InstrumentCatalog
    from app.mcp.budget import InstrumentsBudget
    from test_instrument_catalog import FakeCaller, catalog_handlers

    service = InstrumentCatalog(call=FakeCaller(catalog_handlers()))
    schema = load("instruments.schema.json")

    search = await service.search("SBER")
    favorites = await service.favorites()
    card = await service.card("uid-sber")

    assert_valid(
        {"contractVersion": 1, "items": [instrument_summary_payload(item) for item in search]}, schema
    )
    assert_valid(
        {"contractVersion": 1, "items": [instrument_summary_payload(item) for item in favorites]}, schema
    )
    assert_valid({"contractVersion": 1, "instrument": instrument_card_payload(card)}, schema)


def test_instruments_schema_rejects_broken_payloads() -> None:
    """Схема ловит расхождение: неполная строка и чужой класс не проходят."""
    schema = load("instruments.schema.json")
    item = instruments_item()

    assert not validate({"contractVersion": 1, "items": [item]}, schema), "целая строка проходит схему"

    incomplete = {key: value for key, value in item.items() if key != "lotSize"}
    assert validate({"contractVersion": 1, "items": [incomplete]}, schema), "lotSize обязателен"

    foreign = dict(item, kind="future")
    assert validate({"contractVersion": 1, "items": [foreign]}, schema), "класс вне enum не проходит"


def test_instruments_error_codes_are_in_schema() -> None:
    """Коды ошибок, которые ручки каталога отдают, объявлены в схеме каталога."""
    from app.service.errors import InstrumentNotTradableError, InstrumentsBudgetExhaustedError

    codes = set(load("instruments.schema.json")["$defs"]["ErrorCode"]["enum"])
    own = {InstrumentNotTradableError.code, InstrumentsBudgetExhaustedError.code}
    shared = {"INSTRUMENT_NOT_FOUND", "INVALID_REQUEST", "MCP_TIMEOUT", "MCP_UNAVAILABLE", "INTERNAL"}

    assert own <= codes, f"в схеме каталога нет кодов: {sorted(own - codes)}"
    assert shared <= codes, f"в схеме каталога нет общих кодов: {sorted(shared - codes)}"

def test_instruments_examples_match_schema() -> None:
    """Примеры ответов каталога проходят схему каталога — как принято для остальных контрактов."""
    schema = load("instruments.schema.json")

    assert_valid(load("examples/instruments-response.json"), schema)
    assert_valid(load("examples/instrument-card-response.json"), schema)


def test_error_codes_agree_everywhere() -> None:
    """Коды ошибок совпадают в трёх местах: контракт проверки, контракт каталога и модель API.

    Иначе клиент, собранный по одному контракту, не разберёт ошибку другого: одинаковый конверт
    описан дважды, и расхождение между ними не ловил ни один тест.
    """
    from app.api.schemas import ErrorCode

    check_codes = set(load("check.schema.json")["$defs"]["ErrorCode"]["enum"])
    instruments_codes = set(load("instruments.schema.json")["$defs"]["ErrorCode"]["enum"])
    model_codes = set(get_args(ErrorCode))

    assert instruments_codes <= check_codes, (
        f"в контракте проверки нет кодов каталога: {sorted(instruments_codes - check_codes)}"
    )
    assert model_codes == check_codes, (
        f"модель и контракт расходятся: модель {sorted(model_codes - check_codes)}, "
        f"контракт {sorted(check_codes - model_codes)}"
    )
