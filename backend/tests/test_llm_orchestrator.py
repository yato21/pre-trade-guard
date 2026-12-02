"""Тесты оркестратора: каталог read-only инструментов и проверка выбора (C-012, T-002).

Цикл «план → инструменты → текст» проверяется здесь же, в отдельных тестах ниже.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest

from app.llm.catalog import (
    FORBIDDEN_ACTIONS,
    MAX_CATALOG_SIZE,
    TOOL_CATALOG,
    CatalogError,
    catalog_declarations,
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
    for spec in TOOL_CATALOG:
        lowered = spec.name.lower()
        for action in FORBIDDEN_ACTIONS:
            assert action not in lowered, f"{spec.name} содержит действие «{action}»"


def test_catalog_rejects_side_effect_tools_by_name() -> None:
    """Инструменты с эффектами из реального списка MCP каталогом не принимаются."""
    for name in SIDE_EFFECT_TOOLS:
        with pytest.raises(CatalogError):
            validate_call(name, {"instrumentId": "SBER_TQBR"})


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


# ── Цикл: план, инструменты, текст и проверка чисел (T-003) ────────────────────

from app.llm.client import LLMResponse, LLMTimeout  # noqa: E402
from app.llm.orchestrator import (  # noqa: E402
    MAX_MODEL_CALLS,
    NarrativeResult,
    ToolResult,
    numbers_in_text,
    run_narrative,
    template_text,
)
from fakes.llm import FakeLLM, FakeLLMResponse  # noqa: E402

PAYLOAD = {
    "instrument": {"ticker": "RNFT", "classCode": "TQBR"},
    "order": {"direction": "buy", "quantity": 300, "price": "87.6"},
    "execution": {"totalBps": 22.4, "totalRub": "1498.65"},
    "alternative": {
        "price": "87.30",
        "expectedCostBps": 12.4,
        "deltaVsAsIsBps": 18.99,
        "queueAheadLots": 40,
        "volumeToPriceLots": 180,
    },
}


def tool_call(name: str, arguments: dict, call_id: str = "call_1") -> FakeLLMResponse:
    return FakeLLMResponse(
        content=None,
        tool_calls=[{"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}],
        finish_reason="tool_calls",
        ttft_ms=120.0,
    )


class RecordingExecutor:
    """Исполнитель инструментов: записывает вызовы и отдаёт заготовленные ответы."""

    def __init__(self, answers: dict[str, Any] | None = None, error: Exception | None = None) -> None:
        self.answers = answers or {}
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, name: str, arguments: dict) -> ToolResult:
        self.calls.append((name, arguments))
        if self.error is not None:
            raise self.error
        return ToolResult(data=self.answers.get(name, {"ok": True}), cached=False)


async def test_narrative_uses_tools_then_writes_text() -> None:
    """Модель выбирает инструмент, получает результат и пишет текст без выдуманных чисел."""
    llm = FakeLLM(
        responses=[
            tool_call("invest_get_candles", {"instrumentId": "RNFT_TQBR", "interval": "CANDLE_INTERVAL_1_MIN", "to": "2026-11-27T00:00:00Z"}),
            FakeLLMResponse(content="Заявка на 300 лотов RNFT: издержки 22.4 б.п.", ttft_ms=140.0),
        ]
    )
    executor = RecordingExecutor()

    result = await run_narrative(llm, executor, PAYLOAD, available_tools=["invest_get_candles"])

    assert isinstance(result, NarrativeResult)
    assert result.degraded is False
    assert result.text.startswith("Заявка на 300 лотов RNFT")
    assert result.model_calls == 2
    assert result.ttft_ms == 120.0, "метрика берётся с первого обращения"
    assert result.elapsed_ms is not None and result.elapsed_ms >= 0, "полное время текста измеряется"
    assert executor.calls == [
        ("invest_get_candles", {"instrumentId": "RNFT_TQBR", "interval": "CANDLE_INTERVAL_1_MIN", "to": "2026-11-27T00:00:00Z"})
    ]
    assert [source["tool"] for source in result.sources] == ["invest_get_candles"]
    # Второй запрос к модели обязан нести результат инструмента и тот же каталог.
    second = llm.recorded_calls()[1]
    assert any(message.get("role") == "tool" for message in second["messages"])
    assert second["tools"], "каталог передаётся при каждом обращении"
    assert second["stream"] is True, "поток нужен ради времени до первого токена"


async def test_tool_error_goes_back_to_the_model() -> None:
    """Ошибка инструмента возвращается модели текстом, а не глотается."""
    llm = FakeLLM(
        responses=[
            tool_call("invest_get_orderbook", {"instrumentId": "RNFT_TQBR", "depth": 10}),
            FakeLLMResponse(content="Стакан недоступен, считаю по имеющимся данным: 40 лотов по цене."),
        ]
    )
    executor = RecordingExecutor(error=RuntimeError("нет связи"))

    result = await run_narrative(llm, executor, PAYLOAD, available_tools=["invest_get_orderbook"])

    assert result.degraded is False
    tool_message = next(
        message for message in llm.recorded_calls()[1]["messages"] if message.get("role") == "tool"
    )
    assert "нет связи" in json.loads(tool_message["content"])["error"]
    assert result.model_calls == 2


async def test_repeated_identical_call_is_not_executed_twice() -> None:
    """Повторный вызов с теми же аргументами не исполняется второй раз."""
    llm = FakeLLM(
        responses=[
            FakeLLMResponse(
                content=None,
                tool_calls=[
                    {"id": "a", "type": "function", "function": {"name": "invest_get_orderbook", "arguments": {"instrumentId": "RNFT_TQBR", "depth": 10}}},
                    {"id": "b", "type": "function", "function": {"name": "invest_get_orderbook", "arguments": {"instrumentId": "RNFT_TQBR", "depth": 10}}},
                ],
                finish_reason="tool_calls",
            ),
            FakeLLMResponse(content="Готово: 40 лотов по цене."),
        ]
    )
    executor = RecordingExecutor()

    result = await run_narrative(llm, executor, PAYLOAD)

    assert len(executor.calls) == 1, "второй одинаковый вызов не исполняется"
    assert result.degraded is False


async def test_unknown_tool_is_rejected_before_execution() -> None:
    """Инструмент вне каталога отклоняется, отказ уходит модели и попадает в источники."""
    llm = FakeLLM(
        responses=[
            tool_call("invest_list_signals", {}),
            FakeLLMResponse(content="Данных о сигналах нет, считаю по расчёту: 22.4 б.п."),
        ]
    )
    executor = RecordingExecutor()

    result = await run_narrative(llm, executor, PAYLOAD, available_tools=["invest_get_orderbook"])

    assert executor.calls == [], "вызов вне каталога не исполняется"
    assert result.degraded is False
    assert result.sources[0]["tool"] == "invest_list_signals"


async def test_invented_number_replaces_text_with_template() -> None:
    """Текст с числом, которого нет в расчёте, не показывается: клиент получает шаблон."""
    llm = FakeLLM(
        responses=[
            # Числа не связаны ни с одним значением расчёта: ни округлением, ни усечением.
            FakeLLMResponse(content="Заявка исполнится на 4444 процента при 7777.5 лотах RNFT."),
        ]
    )

    result = await run_narrative(llm, RecordingExecutor(), PAYLOAD)

    assert result.degraded is True
    assert result.reason == "numbers"
    assert result.text == template_text(PAYLOAD)


async def test_rounded_number_is_not_an_invention() -> None:
    """Округление и усечение законного числа — не выдумка.

    Модель пишет «1499 ₽» вместо «1498.65» и «87 ₽» вместо «87.6»: это читаемая форма
    того же расчёта. Раньше такие ответы уходили в шаблон (28% отказов на неликвиде
    и фондах в живом замере 30.11).
    """
    llm = FakeLLM(
        responses=[
            FakeLLMResponse(content="Издержки заявки — 1499 ₽, это 22,4 б.п. от стоимости."),
        ]
    )

    result = await run_narrative(llm, RecordingExecutor(), PAYLOAD)

    assert result.degraded is False
    assert "1499" in result.text


async def test_model_error_gives_template_without_retries() -> None:
    """Любая ошибка модели — шаблон, без повторов."""
    llm = FakeLLM(responses=[LLMTimeout("нет ответа")])

    result = await run_narrative(llm, RecordingExecutor(), PAYLOAD)

    assert result.degraded is True
    assert result.reason == "model:LLMTimeout"
    assert result.model_calls == 1
    assert len(llm.recorded_calls()) == 1, "повторов нет"
    assert result.text == template_text(PAYLOAD)


async def test_direct_text_without_tools_is_accepted() -> None:
    """Ответ без вызовов инструментов принимается сразу."""
    llm = FakeLLM(responses=[FakeLLMResponse(content="Издержки как есть: 22.4 б.п., альтернатива 87.30.")])

    result = await run_narrative(llm, RecordingExecutor(), PAYLOAD)

    assert result.degraded is False
    assert result.model_calls == 1


async def test_empty_text_gives_template() -> None:
    """Пустой ответ модели — шаблон с пометкой."""
    llm = FakeLLM(responses=[FakeLLMResponse(content="   ")])

    result = await run_narrative(llm, RecordingExecutor(), PAYLOAD)

    assert result.degraded is True
    assert result.reason == "empty"


async def test_model_call_bound_is_enforced() -> None:
    """Модель не может бесконечно просить инструменты: цикл ограничен."""
    llm = FakeLLM(
        responses=[
            tool_call("invest_get_orderbook", {"instrumentId": "RNFT_TQBR"}, call_id=f"call_{index}")
            for index in range(MAX_MODEL_CALLS + 2)
        ]
    )

    result = await run_narrative(llm, RecordingExecutor(), PAYLOAD)

    assert result.model_calls == MAX_MODEL_CALLS
    assert result.degraded is True
    assert len(llm.recorded_calls()) == MAX_MODEL_CALLS


def test_template_text_uses_only_payload_numbers() -> None:
    """Шаблонный текст собирается из расчёта и не содержит чисел вне него."""
    text = template_text(PAYLOAD)

    assert "RNFT" in text and "300" in text
    assert numbers_in_text(text) <= numbers_in_payload_numbers()


def numbers_in_payload_numbers() -> set[str]:
    from app.llm.orchestrator import numbers_in_payload

    return numbers_in_payload(PAYLOAD)


async def test_available_tools_filter_narrows_the_catalog() -> None:
    """Каталог, переданный модели, можно сузить: модель видит только разрешённое."""
    llm = FakeLLM(responses=[FakeLLMResponse(content="Данных достаточно: 22.4 б.п.")])

    await run_narrative(llm, RecordingExecutor(), PAYLOAD, available_tools=["invest_get_orderbook"])

    tools = llm.recorded_calls()[0]["tools"]
    assert [tool["function"]["name"] for tool in tools] == ["invest_get_orderbook"]


def test_separators_of_any_kind_do_not_create_invented_numbers() -> None:
    """«1 000», «1 000» с узким пробелом и «1000» — одно и то же число."""
    from app.llm.orchestrator import numbers_in_payload

    payload = {"book": {"volume": 1000}}

    for written in ("1000", "1 000", "1\u00a0000", "1\u202f000"):
        assert numbers_in_text(written) <= numbers_in_payload(payload), written


def test_negative_numbers_are_not_invented() -> None:
    """Минус перед числом не делает его выдуманным: знак не проверяется осознанно."""
    from app.llm.orchestrator import numbers_in_payload

    payload = {"execution": {"totalBps": -3.5}}

    for written in ("-3.5", "\u22123.5", "3.5", "-3,5"):
        assert numbers_in_text(written) <= numbers_in_payload(payload), written


def test_meta_fields_do_not_license_numbers() -> None:
    """Идентификаторы и метки времени не дают права писать их цифры в тексте."""
    from app.llm.orchestrator import numbers_in_payload

    payload = {
        "requestId": "7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11",
        "latencyMs": 429,
        "snapshotAt": "2026-11-17T09:30:00Z",
        "sources": [{"tool": "invest_get_orderbook", "at": "2026-11-17T09:30:00Z", "cached": False}],
        "execution": {"totalBps": 22.4},
    }

    allowed = numbers_in_payload(payload)

    assert "22.4" in allowed
    assert "2026" not in allowed, "год из метки времени не должен становиться законным числом"
    assert "429" not in allowed, "задержка ответа — не число расчёта"
    assert not any("7" in value and len(value) > 4 for value in allowed), "цифры UUID не в счёт"


def test_thousands_grouping_is_not_read_as_decimal() -> None:
    """«1 500» — полторы тысячи, а не полтора: иначе проверка пропускает ошибку."""
    from app.llm.orchestrator import numbers_in_payload

    payload = {"order": {"quantity": 1500}}

    assert numbers_in_text("1 500 лотов") <= numbers_in_payload(payload)
    assert "1500" in numbers_in_text("1\u202f500 лотов")


def test_parse_timeout_survives_garbage() -> None:
    """Опечатка в LLM_TIMEOUT не должна ронять запрос: значение по умолчанию."""
    from app.llm.client import DEFAULT_LLM_TIMEOUT_SECONDS, parse_timeout

    assert parse_timeout("7.5") == 7.5
    assert parse_timeout("пять") == DEFAULT_LLM_TIMEOUT_SECONDS
    assert parse_timeout("") == DEFAULT_LLM_TIMEOUT_SECONDS
    assert parse_timeout(None) == DEFAULT_LLM_TIMEOUT_SECONDS
    assert parse_timeout("-1") == DEFAULT_LLM_TIMEOUT_SECONDS


# ── Проекция payload для модели: без повторов, без потери чисел, без внутренних имён ──

SOURCES = [{"tool": f"invest_get_tool_{index}", "at": "2026-11-17T09:30:00+00:00", "cached": False}
           for index in range(12)]
FLAGGED = {
    **PAYLOAD,
    "contractVersion": 1,
    "requestId": "00000000-1111-2222-3333-444444444444",
    "latencyMs": 429,
    "snapshotAt": "2026-11-17T09:30:00Z",
    "sources": SOURCES,
    "warnings": [],
    "flags": [
        {"id": flag_id, "severity": "warning", "values": [22.4], "message": "Сообщение флага.",
         "sources": SOURCES, "estimated": False}
        for flag_id in ("slippage", "concentration", "margin", "costs", "eligibility")
    ],
}


def test_projection_drops_service_fields_and_snapshot_time() -> None:
    """Проекция убирает всё служебное: списки источников, id запроса, задержку и метку снимка.

    Метки снимка нет намеренно: её цифры запрещены как числа расчёта, и модель, назвав время
    проверки, получала бы шаблон вместо текста.
    """
    from app.llm.orchestrator import project_payload

    projected = project_payload(FLAGGED)

    assert all("sources" not in flag for flag in projected["flags"])
    assert "sources" not in projected
    assert "requestId" not in projected and "latencyMs" not in projected
    assert "snapshotAt" not in projected
    assert "2026" not in str(projected), "год из метки не должен попадать модели"


def test_projection_keeps_numbers_is_non_mutating_and_smaller() -> None:
    """Проекция не меняет набор чисел, не портит исходный ответ и заметно короче входа."""
    import json

    from app.llm.orchestrator import numbers_in_payload, project_payload

    projected = project_payload(FLAGGED)
    assert numbers_in_payload(projected) == numbers_in_payload(FLAGGED), "проверка текста так же строга"

    projected["flags"][0]["message"] = "испорчено"
    projected["order"]["quantity"] = 999
    assert FLAGGED["flags"][0]["message"] == "Сообщение флага.", "проекция — копия"
    assert FLAGGED["order"]["quantity"] == 300, "исходный запрос не меняется"

    full = len(json.dumps(FLAGGED, ensure_ascii=False))
    smaller = len(json.dumps(project_payload(FLAGGED), ensure_ascii=False))
    assert smaller < full / 2, f"экономия входа меньше половины: {smaller} из {full}"


@pytest.mark.asyncio
async def test_model_receives_projection_without_internal_names() -> None:
    """В сообщении модели нет ни списков источников, ни имён инструментов."""
    llm = FakeLLM(responses=[FakeLLMResponse(content="Текст карточки.")])

    await run_narrative(llm, RecordingExecutor(), FLAGGED)

    message = json.dumps(llm.recorded_calls(), ensure_ascii=False)
    assert "invest_get_tool" not in message, "имена инструментов — внутренние идентификаторы"
    assert '"at":' not in message, "метки времени источников модели не нужны"


# ── C-015: инструкция для человека, производные числа и режим инструментов ──

DERIVED_PAYLOAD = {
    "instrument": {"ticker": "SBER", "classCode": "TQBR", "lotSize": 10},
    "order": {"direction": "buy", "quantity": 100, "price": "286.00"},
    "book": {"bestBid": "285.99", "bestAsk": "286.01", "mid": "286.00", "spreadBps": 0.7},
    "execution": {"is": {"totalBps": 22.4, "totalRub": "640.00"}},
}


def test_prompt_reads_as_plain_language_without_unconditional_tool_rule() -> None:
    """Инструкция требует двух фраз без чисел и запрещает прогноз, мягкие оценки и служебные имена."""
    import re

    from app.llm.orchestrator import STYLE_EXAMPLE, SYSTEM_PROMPT, TOOLS_RULE

    assert "Ровно два предложения" in SYSTEM_PROMPT
    assert "до 320 знаков" in SYSTEM_PROMPT
    assert "Никаких чисел, процентов и базисных пунктов" in SYSTEM_PROMPT
    assert "а не «покрытие обеспечения» и не «покрытие ГО»" in SYSTEM_PROMPT
    assert "не «заявка исполнится», а «заявка исполняется" in SYSTEM_PROMPT
    assert "не «доля превысит порог», а «доля превышает" in SYSTEM_PROMPT
    assert "не «обеспечение окажется ниже», а «обеспечение ниже»" in SYSTEM_PROMPT
    assert "латиницей — только тикер" in SYSTEM_PROMPT
    assert "Пример стиля" in STYLE_EXAMPLE
    assert "Видимого объёма" in STYLE_EXAMPLE
    assert not re.search(r"\d", STYLE_EXAMPLE), "в примере стиля не должно быть чисел"
    assert "инструмент" not in SYSTEM_PROMPT.lower(), "правило про инструменты живёт отдельно"
    assert "вызови подходящий" in TOOLS_RULE


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("available_tools", "expected_tools", "rule_expected"),
    [
        (None, None, False),
        (["invest_get_candles"], ["invest_get_candles"], True),
    ],
)
async def test_tools_are_sent_only_when_enabled_explicitly(
    available_tools: list[str] | None, expected_tools: list[str] | None, rule_expected: bool
) -> None:
    """Инструменты opt-in: без явного списка объявлений и правила нет, с явным — есть."""
    llm = FakeLLM(responses=[FakeLLMResponse(content="Издержки 22.4 б.п.", ttft_ms=10.0)])

    await run_narrative(llm, RecordingExecutor(), PAYLOAD, available_tools=available_tools)

    call = llm.recorded_calls()[0]
    names = None if call["tools"] is None else [d["function"]["name"] for d in call["tools"]]
    assert names == expected_tools
    assert ("вызови подходящий" in call["messages"][0]["content"]) is rule_expected


def test_derived_numbers_are_computed_by_code() -> None:
    """Человеческие числа считает код: копейки разницы, сумма заявки и доля издержек."""
    from app.llm.orchestrator import derived_numbers

    derived = derived_numbers(DERIVED_PAYLOAD)

    assert derived["spreadRub"] == "0.02"
    assert derived["spreadRubText"] == "2,0 коп."
    assert derived["orderValueRub"] == "286000.00"
    assert derived["costRub"] == "640.00"
    assert derived["costSharePercent"] == "0.22"


@pytest.mark.asyncio
async def test_model_sees_derived_numbers_and_may_cite_them() -> None:
    """Производные числа попадают в сообщение модели и проходят проверку чисел."""
    llm = FakeLLM(
        responses=[
            FakeLLMResponse(
                content="Заявка на 286 000 ₽: издержки 640 ₽, это 0.22% суммы. Это расчёт на момент проверки.",
                ttft_ms=10.0,
            )
        ]
    )

    result = await run_narrative(llm, RecordingExecutor(), DERIVED_PAYLOAD)

    message = llm.recorded_calls()[0]["messages"][1]["content"]
    assert '"derived"' in message and "spreadRub" in message
    assert result.degraded is False, result.reason


def test_derived_includes_fees_slippage_and_market_estimate() -> None:
    """Комиссия и проскальзывание считаются отдельно; маркет-заявка помечается оценкой."""
    from app.llm.orchestrator import derived_numbers

    payload = {
        "instrument": {"ticker": "SBER", "lotSize": 10},
        "order": {"direction": "buy", "quantity": 100, "price": None},
        "book": {"bestBid": "285.99", "bestAsk": "286.01", "mid": "286.00"},
        "execution": {
            "asIs": {"vwap": "286.00", "slippageBps": 2.5},
            "is": {"feesBps": 1.5, "totalBps": 22.4, "totalRub": "640.40"},
        },
    }

    derived = derived_numbers(payload)

    assert derived["orderValueRub"] == "286000.00"
    assert derived["orderValueIsEstimate"] is True
    assert derived["feesRub"] == "42.90"
    assert derived["slippageRub"] == "71.50"
    assert derived["costSharePercent"] == "0.22"
    assert derived["costRubText"].endswith("₽")


def test_prompt_bench_excludes_templates_from_metrics() -> None:
    """Замер языка не считает шаблон текстом модели."""
    from app.tools.prompt_bench import summarize

    rows = [
        {"text": "Заявка: покупка 10 лотов SBER.", "degraded": True, "reason": "numbers", "usable": False,
         "metrics": {"clean": True, "hasRuble": False, "hasDegenerateCaveat": None, "sentences": 1}},
        {"text": "Издержки 640 ₽.", "degraded": False, "reason": None, "usable": True,
         "metrics": {"clean": True, "hasRuble": True, "hasDegenerateCaveat": None, "sentences": 1}},
    ]

    summary = summarize(rows)

    assert summary["usableTexts"] == 1 and summary["degradedTexts"] == 1
    assert summary["rubleShare"] == 100


async def test_narrative_injects_account_id_when_tool_requires_it() -> None:
    """Инструмент расчёта по заявке требует счёт: код подставляет его сам, модель счёта не видит."""
    llm = FakeLLM(
        responses=[
            tool_call("invest_get_order_price", {
                "instrumentId": "SBER_TQBR", "quantity": 10, "direction": "buy",
                "price": {"units": "300", "nano": 150000000},
            }),
            FakeLLMResponse(content="Комиссия учтена, издержки в пределах нормы."),
        ]
    )
    executor = RecordingExecutor()

    result = await run_narrative(
        llm, executor, PAYLOAD, available_tools=["invest_get_order_price"],
        account_id="8babf739-2266-48fb-ac8e-2ade1f25035d",
    )

    assert result.degraded is False
    name, arguments = executor.calls[0]
    assert name == "invest_get_order_price"
    assert arguments["accountId"] == "8babf739-2266-48fb-ac8e-2ade1f25035d"
    message = str(llm.recorded_calls()[0]["messages"])
    assert "8babf739" not in message, "идентификатор счёта модели не показываем"


def test_inject_context_arguments_rules() -> None:
    """Счёт подставляется в счётовые инструменты и всегда наш, а не названный моделью.

    Выдуманный моделью идентификатор проходил насквозь, брокер отвечал «Account not found»,
    и объяснение уходило в «оценку, а не подтверждённую позицию» (разбор 30.11.2026).
    """
    from app.llm.catalog import inject_context_arguments

    injected = inject_context_arguments("invest_get_order_price", {"quantity": 1}, "acc-1")
    assert injected["accountId"] == "acc-1"

    untouched = inject_context_arguments("invest_get_candles", {"instrumentId": "SBER_TQBR"}, "acc-1")
    assert "accountId" not in untouched

    # Наш счёт сильнее: иначе модель может сослаться на несуществующий счёт.
    overridden = inject_context_arguments("invest_get_order_price", {"accountId": "own"}, "acc-1")
    assert overridden["accountId"] == "acc-1", "счёт заявки не должен подменяться моделью"

    # Если счёта в запросе нет, чужой идентификатор не выдумываем — оставляем как есть.
    untouched_account = inject_context_arguments("invest_get_order_price", {"accountId": "own"}, None)
    assert untouched_account["accountId"] == "own"

    portfolio = inject_context_arguments("invest_get_portfolio", {}, "acc-1")
    assert portfolio["accountId"] == "acc-1"
    assert portfolio["responseView"] == ["FULL"], "портфель просим полным видом"

    own_view = inject_context_arguments("invest_get_portfolio", {"responseView": ["BASE"]}, "acc-1")
    assert own_view["responseView"] == ["BASE"], "выбор модели не перекрываем"


def test_russian_number_writing_stays_inside_the_calculation() -> None:
    """«300 200,00 ₽» и «2,51 б.п.» — те же числа расчёта, а не выдуманные."""
    from app.llm.orchestrator import format_bps, format_money, format_number, numbers_in_payload

    payload = {
        "order": {"price": "300.20"},
        "execution": {"orderValueRub": "300200.00", "is": {"totalBps": 2.51}},
    }
    text = (
        f"Сумма заявки — {format_money(Decimal('300200.00'))}, издержки — "
        f"{format_bps(Decimal('2.51'))}, цена {format_number('300.20')} ₽."
    )

    assert "300\u00a0200,00 ₽" in text and "2,51 б.п." in text and "300,20 ₽" in text
    assert numbers_in_text(text) <= numbers_in_payload(payload)


def test_model_projection_writes_numbers_in_russian() -> None:
    """Модель видит числа в русской записи, но идентификаторы и даты не переписаны."""
    from app.llm.orchestrator import project_payload

    payload = {
        "instrument": {"ticker": "SU26238RMFS4", "lotSize": 1},
        "order": {"price": "300.20", "quantity": 10},
        "snapshotAt": "2026-12-02T03:00:00Z",
        "flags": [
            {
                "id": "margin",
                "message": "Покрытие ГО после сделки 1.18 ниже порога 1.50. До требования 120000.00 ₽.",
            }
        ],
        "warnings": ["Нет минутных свечей: вероятность исполнения не построена."],
    }

    projected = project_payload(payload)

    assert projected["order"]["price"] == "300,20"
    assert projected["flags"][0]["message"] == (
        "Покрытие ГО после сделки 1,18 ниже порога 1,50. До требования 120\u00a0000,00 ₽."
    )
    assert projected["instrument"]["ticker"] == "SU26238RMFS4"
    assert payload["snapshotAt"] == "2026-12-02T03:00:00Z"
    # Исходный ответ не переписан: русская запись живёт только в проекции для модели.
    assert payload["order"]["price"] == "300.20"


def test_fallback_template_writes_money_in_russian() -> None:
    """Шаблон без модели называет сумму заявки и издержки в русской записи."""
    payload = {
        **PAYLOAD,
        "execution": {**PAYLOAD["execution"], "orderValueRub": "300200.00"},
    }

    text = template_text(payload)

    assert "Сумма заявки — 300\u00a0200,00 ₽" in text
    assert "б.п." in text
    from app.llm.orchestrator import numbers_in_payload

    allowed = numbers_in_payload(payload) | numbers_in_payload({"derived": {"orderValueRub": "300200.00"}})
    assert numbers_in_text(text) <= allowed


def test_fallback_template_survives_incomplete_alternative() -> None:
    """Фолбэк — последний рубеж: неполная альтернатива не должна его ронять."""
    payload = {
        **PAYLOAD,
        "alternative": {"price": "300.20", "expectedCostBps": None},
    }

    text = template_text(payload)

    assert "Альтернатива" not in text
    assert "SBER" in text or "RNFT" in text


def test_text_formatting_keeps_identifiers_urls_and_dates() -> None:
    """Русская запись чисел не трогает идентификаторы, ссылки и время внутри фразы."""
    from app.llm.orchestrator import format_number, format_prose

    assert format_prose("https://example.test/1234567 и 300.15 ₽") == (
        "https://example.test/1234567 и 300,15 ₽"
    )
    assert format_prose("SU26238RMFS4: цена 300.15") == "SU26238RMFS4: цена 300,15"
    assert format_prose("снимок 2026-12-02T03:00:00Z") == "снимок 2026-12-02T03:00:00Z"
    assert format_prose("тикер SU26238RMFS4") == "тикер SU26238RMFS4"
    assert format_number("-300.15") == "-300,15"
    assert format_number("\u2212300.15") == "-300,15"

    from app.llm.orchestrator import project_payload

    projected = project_payload(
        {"m": "SU26238RMFS4: цена 300.15", "id": "SU26238RMFS4", "url": "https://x/1234567"}
    )
    assert projected["m"] == "SU26238RMFS4: цена 300,15"
    assert projected["id"] == "SU26238RMFS4"
    assert projected["url"] == "https://x/1234567"


def test_prompt_bench_measures_russian_numbers_and_paragraphs() -> None:
    """Замер видит русскую запись чисел, один абзац и служебные имена полей."""
    from app.tools.prompt_bench import summarize, text_metrics

    human = text_metrics(
        "Покупаете 10 лотов SBER примерно за 3 000,00 ₽. Доля бумаги после сделки 31,5% при пороге 25%.",
        tickers=["SBER"],
    )
    dry = text_metrics("Объём покрытия 1.0, уровень достаточности 3.2 на 3001.00 ₽.", tickers=["SBER"])

    assert human["dotDecimals"] == 0 and human["paragraphs"] == 1
    assert dry["dotDecimals"] >= 2 and dry["fieldPhrases"]

    summary = summarize(
        [
            {"text": "а", "usable": True, "invented": [], "metrics": human},
            {"text": "б", "usable": True, "invented": ["9"], "metrics": dry},
        ]
    )
    assert summary["commaNumbersShare"] == 50
    assert summary["singleParagraphShare"] == 100
    assert summary["fieldPhraseTexts"] == 1
