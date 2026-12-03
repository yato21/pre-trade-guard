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


# ── T-004 и T-005: цикл расследования, пакет доказательств и верификатор ──

import pytest

from fakes.llm import FakeLLM, FakeLLMResponse

from app.llm.investigation import (
    MAX_INVESTIGATION_TOOL_CALLS,
    ToolEvidence,
    write_explanation,
    run_investigation,
)
from app.llm.orchestrator import ToolResult

PAYLOAD = {
    "instrument": {"ticker": "SBER", "classCode": "TQBR"},
    "order": {"direction": "buy", "quantity": 10, "price": "286.00"},
    "book": {"bestBid": "285.99", "bestAsk": "286.01", "spreadBps": 0.7},
    "anomalies": [{"kind": "spread_skew", "severity": "warning", "actual": 40.0, "threshold": 5.0}],
}
ANOMALIES = PAYLOAD["anomalies"]


class Executor:
    """Исполнитель инструментов: пишет вызовы и отдаёт заготовленные ответы."""

    def __init__(self, answers: dict[str, object] | None = None, error: Exception | None = None) -> None:
        self.answers = answers or {}
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, name: str, arguments: dict) -> ToolResult:
        self.calls.append((name, arguments))
        if self.error is not None:
            raise self.error
        return ToolResult(data=self.answers.get(name, {"items": [{"title": "новость"}]}), cached=False)


def call(name: str, arguments: dict, call_id: str = "c1") -> dict:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def evidence_response(*calls: dict) -> FakeLLMResponse:
    return FakeLLMResponse(tool_calls=list(calls), finish_reason="tool_calls", ttft_ms=90.0)


@pytest.mark.asyncio
async def test_calm_order_does_not_call_model_or_tools() -> None:
    """Без аномалий расследование не начинается: ни модели, ни инструментов."""
    llm = FakeLLM()
    executor = Executor()

    result = await run_investigation(llm, executor, PAYLOAD, [])

    assert result.text == "" and result.degraded is False
    assert llm.recorded_calls() == [] and executor.calls == []


@pytest.mark.asyncio
async def test_anomaly_starts_required_tool_phase() -> None:
    """Аномалия запускает сбор: tool_choice required, пакет с инструментом, временем и аргументами."""
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_news", {"instrumentId": "SBER_TQBR", "limit": 5})),
        FakeLLMResponse(content="По бумаге 10 новостей за день.", ttft_ms=70.0),
    ])
    executor = Executor({"invest_get_news": {"items": [{"title": "SBER вырос"}]}})

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    options = llm.recorded_calls()[0]["options"]
    assert options["tool_choice"] == "required"
    assert executor.calls == [("invest_get_news", {"instrumentId": "SBER_TQBR", "limit": 5})]
    assert len(result.evidence) == 1
    item = result.evidence[0]
    assert item.tool == "invest_get_news" and item.at and item.arguments
    assert "новостей" in item.summary or "записей" in item.summary
    assert result.degraded is False


@pytest.mark.asyncio
async def test_same_tool_call_is_executed_once() -> None:
    """Повторный одинаковый вызов не исполняется второй раз."""
    llm = FakeLLM(responses=[
        evidence_response(
            call("invest_get_news", {"instrumentId": "SBER_TQBR"}, "a"),
            call("invest_get_news", {"instrumentId": "SBER_TQBR"}, "b"),
        ),
        FakeLLMResponse(content="Новости по бумаге.", ttft_ms=10.0),
    ])
    executor = Executor()

    await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert len(executor.calls) == 1


@pytest.mark.asyncio
async def test_tool_error_becomes_evidence_for_the_writer() -> None:
    """Отказ инструмента попадает в пакет доказательств: писатель видит его и не выдумывает."""
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_news", {"instrumentId": "SBER_TQBR"})),
        FakeLLMResponse(content="Данные по новостям недоступны, причина не установлена.", ttft_ms=10.0),
    ])
    executor = Executor(error=RuntimeError("MCP недоступен"))

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert result.sources and result.sources[0]["error"] is True
    assert result.evidence and "ошибка вызова" in result.evidence[0].summary
    writer_messages = llm.recorded_calls()[1]["messages"]
    assert "MCP недоступен" in str(writer_messages), "писатель должен видеть текст ошибки"
    assert result.degraded is False


@pytest.mark.asyncio
async def test_tool_budget_is_enforced() -> None:
    """Больше четырёх вызовов за расследование не исполняется."""
    calls = [
        call("invest_get_news", {"instrumentId": f"SBER_TQBR", "limit": index + 1}, f"c{index}")
        for index in range(MAX_INVESTIGATION_TOOL_CALLS + 2)
    ]
    llm = FakeLLM(responses=[evidence_response(*calls), FakeLLMResponse(content="Итог.", ttft_ms=10.0)])
    executor = Executor()

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert len(executor.calls) <= MAX_INVESTIGATION_TOOL_CALLS
    assert len(result.evidence) == len(executor.calls)


@pytest.mark.asyncio
async def test_invented_number_degrades_explanation() -> None:
    """Число вне расчёта и вне ответов инструментов заменяет текст деградацией."""
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_news", {"instrumentId": "SBER_TQBR"})),
        FakeLLMResponse(content="Причина в новости от 17 января 2024 года.", ttft_ms=10.0),
    ])
    executor = Executor({"invest_get_news": {"items": [{"title": "Без числовых дат"}]}})

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert result.degraded is True and result.reason == "numbers"
    assert "2024" in result.invented_numbers or "17" in result.invented_numbers
    assert result.text.startswith("Проверено:"), "вместо пустоты — шаблон с перечнем проверенного"
    assert "Причина не установлена" in result.text


@pytest.mark.asyncio
async def test_unknown_ticker_degrades_explanation() -> None:
    """Бумага, которой нет в пакете доказательств, не может быть названа в тексте."""
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_news", {"instrumentId": "SBER_TQBR"})),
        FakeLLMResponse(content="Причина та же, что у GAZP: распродажа.", ttft_ms=10.0),
    ])
    executor = Executor({"invest_get_news": {"items": [{"title": "новость без тикеров"}]}})

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert result.degraded is True and result.reason == "tickers"
    assert result.text.startswith("Проверено:")


@pytest.mark.asyncio
async def test_ticker_from_evidence_is_allowed() -> None:
    """Бумага из доказательств упоминается свободно: связь подтверждена данными."""
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_news", {"instrumentId": "GAZP_TQBR"})),
        FakeLLMResponse(content="Новости GAZP объясняют движение сектора.", ttft_ms=10.0),
    ])
    executor = Executor({"invest_get_news": {"items": [{"ticker": "GAZP", "title": "новость"}]}})

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert result.degraded is False
    assert "GAZP" in result.text


@pytest.mark.asyncio
async def test_budget_counts_failed_attempts() -> None:
    """Бюджет считает попытки: отказы не позволяют обойти предел в четыре вызова."""
    calls = [call("invest_get_news", {"instrumentId": "SBER_TQBR", "limit": index + 1}, f"c{index}")
             for index in range(6)]
    llm = FakeLLM(responses=[evidence_response(*calls), FakeLLMResponse(content="Итог.", ttft_ms=10.0)])
    executor = Executor(error=RuntimeError("отказ"))

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert len(executor.calls) == MAX_INVESTIGATION_TOOL_CALLS


@pytest.mark.asyncio
async def test_technical_terms_are_not_tickers() -> None:
    """Термины вроде VWAP не считаются бумагами: ложной деградации нет."""
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_news", {"instrumentId": "SBER_TQBR"})),
        FakeLLMResponse(content="Исполнение по VWAP близко к расчётному, причина не установлена.", ttft_ms=10.0),
    ])
    executor = Executor({"invest_get_news": {"items": [{"title": "новость"}]}})

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert result.degraded is False


@pytest.mark.asyncio
async def test_cyrillic_names_are_not_checked_documented_boundary() -> None:
    """Граница проверки: кириллические названия не сверяются с пакетом.

    Словаря названий бумаг у нас нет, а проверка заглавных русских слов давала бы ложные
    деградации на «Сбербанк» и «Россия». Граница записана в ADR-0017.
    """
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_news", {"instrumentId": "SBER_TQBR"})),
        FakeLLMResponse(content="Причина в новостях Сбербанка, связь не подтверждена.", ttft_ms=10.0),
    ])
    executor = Executor({"invest_get_news": {"items": [{"title": "новость"}]}})

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert result.degraded is False


@pytest.mark.asyncio
async def test_account_id_is_injected_and_not_exposed_to_model() -> None:
    """Счёт подставляется в аргументы инструментов, а модели его идентификатор не показывается."""
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_portfolio", {})),
        FakeLLMResponse(content="Портфель получен, причина не установлена.", ttft_ms=10.0),
    ])
    executor = Executor({"invest_get_portfolio": {"positions": []}})

    result = await run_investigation(
        llm, executor, PAYLOAD, ANOMALIES, account_id="8babf739-2266-48fb-ac8e-2ade1f25035d"
    )

    name, arguments = executor.calls[0]
    assert name == "invest_get_portfolio"
    assert arguments["accountId"] == "8babf739-2266-48fb-ac8e-2ade1f25035d"
    assert arguments["responseView"] == ["FULL"], "портфель запрашиваем с позициями"
    message = str(llm.recorded_calls()[0]["messages"])
    assert "8babf739" not in message, "идентификатор счёта модели не показываем"
    assert "подставится" in message
    assert result.degraded is False


def test_prompts_forbid_arithmetic_and_stale_windows() -> None:
    """Инструкции запрещают считать отношения и брать старые окна данных."""
    from app.llm.investigation import INVESTIGATION_PROMPT, WRITER_PROMPT

    assert "Не считай сам" in WRITER_PROMPT
    assert "в 2 раза шире" in WRITER_PROMPT
    assert "если такого" in WRITER_PROMPT, "сравнение с примером тоже запрещено"
    assert "Окно данных бери вокруг момента проверки" in INVESTIGATION_PROMPT
    assert "прошлые месяцы и годы" in INVESTIGATION_PROMPT


def test_writer_prompt_is_laconic_and_writes_numbers_in_russian() -> None:
    """Текст причины — две-три фразы, числа по-русски: запятая и разряды (C-044)."""
    from app.llm.investigation import WRITER_PROMPT

    assert "Ровно два—три предложения" in WRITER_PROMPT
    assert "без списков и заголовков" in WRITER_PROMPT
    assert "десятичная запятая" in WRITER_PROMPT
    assert "21,13 б.п." in WRITER_PROMPT, "пример показывает русскую запись числа"
    assert "Даты и время не называй" in WRITER_PROMPT, "часы и даты в тексте не нужны"


def test_writer_prompt_forbids_internal_names() -> None:
    """Писатель не называет виды аномалий, имена полей и инструменты."""
    from app.llm.investigation import WRITER_PROMPT

    assert "виды аномалий" in WRITER_PROMPT
    assert "имена полей" in WRITER_PROMPT
    assert "инструменты" in WRITER_PROMPT
    assert "на человеческий язык" in WRITER_PROMPT


def test_facts_and_template_use_human_tool_names() -> None:
    """Клиент видит человеческие названия инструментов, а не invest_get_*."""
    from app.llm.investigation import _summary, template_explanation, tool_label

    assert tool_label("invest_get_news") == "новости"
    assert tool_label("invest_get_candles") == "свечи"
    assert tool_label("invest_unknown_tool") == "invest_unknown_tool", "неизвестное остаётся как есть"

    summary = _summary("invest_get_orderbook", {"bids": [1, 2], "asks": [1]})
    assert summary == "стакан: уровней покупки 2, продажи 1"
    assert "invest_get_" not in summary

    template = template_explanation([
        ToolEvidence(tool="invest_get_news", at="2026-11-28T10:00:00Z", arguments={},
                     summary=_summary("invest_get_news", {"items": [1, 2]}), content="{}"),
        ToolEvidence(tool="invest_get_candles", at="2026-11-28T10:00:00Z", arguments={},
                     summary=_summary("invest_get_candles", {"candles": [1]}), content="{}"),
    ])
    assert "инвести" not in template.lower() and "invest_get_" not in template
    assert "новости: записей 2" in template and "свечи: свечей 1" in template


def test_investigation_message_contains_derived_numbers() -> None:
    """Готовые числа посчитаны кодом и переданы писателю: считать самому не нужно."""
    import asyncio

    from app.llm.investigation import collect_evidence

    payload = {
        "instrument": {"ticker": "SBER", "lotSize": 10},
        "order": {"direction": "buy", "quantity": 100, "price": "300.15"},
        "book": {"bestBid": "300.05", "bestAsk": "300.15", "mid": "300.10"},
        "execution": {"is": {"feesBps": 1.5, "totalRub": "95.00"}},
    }
    llm = FakeLLM(responses=[evidence_response(call("invest_get_news", {"instrumentId": "SBER_TQBR"})),
                             FakeLLMResponse(content="Текст.", ttft_ms=10.0)])

    asyncio.get_event_loop_policy()
    asyncio.run(collect_evidence(llm, Executor(), payload, ANOMALIES))

    message = str(llm.recorded_calls()[0]["messages"])
    assert "Готовые числа" in message and "orderValueRub" in message
    assert "feesRub" in message


def test_investigation_catalog_matches_sandbox_schema() -> None:
    """Типы аргументов каталога совпадают со схемой песочницы: иначе модель зовёт инструмент неверно."""
    import json
    from pathlib import Path

    from app.llm.catalog import INVESTIGATION_TOOLS, TOOL_CATALOG

    reference = json.loads(
        (Path(__file__).resolve().parents[2] / "reference/mcp/mcp-tools-sandbox.json").read_text(encoding="utf-8")
    )
    sandbox = {tool["name"]: tool for tool in reference}

    def declared_type(schema: dict) -> str:
        if "type" in schema:
            return schema["type"]
        for key in ("anyOf", "oneOf"):
            if key in schema:
                return "/".join(sorted({item.get("type", "?") for item in schema[key]}))
        return "?"

    # Проверяем оба каталога: расследование и общий (инструменты включаются явным списком).
    unique = {spec.name: spec for spec in (*TOOL_CATALOG, *INVESTIGATION_TOOLS)}

    mismatches = []
    for spec in unique.values():
        tool = sandbox.get(spec.name)
        if tool is None:
            mismatches.append(f"{spec.name}: нет в песочнице")
            continue
        schema = tool.get("inputSchema") or {}
        properties = schema.get("properties") or {}
        for name, declared in (spec.properties or {}).items():
            if name not in properties:
                mismatches.append(f"{spec.name}.{name}: нет в песочнице")
            elif declared.get("type") != declared_type(properties[name]):
                mismatches.append(
                    f"{spec.name}.{name}: у нас {declared.get('type')}, в песочнице {declared_type(properties[name])}"
                )
        if set(spec.required) != set(schema.get("required") or []):
            mismatches.append(f"{spec.name}: required расходится со схемой")

    assert not mismatches, "каталог расходится со схемой песочницы: " + "; ".join(mismatches)


def test_summary_counts_records_and_never_shows_field_names() -> None:
    """Список описывается количеством, а не именами полей: клиент видит факты, не схему ответа."""
    from app.llm.investigation import _summary

    summary = _summary("invest_get_last_trades", {"priceCurrency": "rub", "trades": [1, 2, 3]})
    assert summary == "последние сделки: сделок 3"
    assert "поля" not in summary

    assert _summary("invest_get_last_trades", {"priceCurrency": "rub", "trades": []}) == "последние сделки: сделок 0"
    assert _summary("invest_get_portfolio", {"expectedYield": {"value": "1"}, "totalAmountPortfolio": {"value": "2"}}) == (
        "портфель: данные получены"
    )
    assert _summary("invest_get_news", {"news": []}) == "новости: новостей 0"
    assert _summary("invest_get_insider_deals", {"insiderDeals": [1, 2]}) == "сделки инсайдеров: сделок инсайдеров 2"

@pytest.mark.asyncio
async def test_rounded_evidence_number_is_not_an_invention() -> None:
    """Числа из инструментов законны, и их округление — тоже.

    Модель цитирует данные инструментов: «22526854» пишет как «22,5 млн», «64.9825» —
    как «64,98». Раньше проверка требовала точного совпадения строки, поэтому объяснение
    уходило в шаблон с подписью «в ответе модели были числа, которых нет в расчёте»
    (жалоба приёмки 30.11). Настоящая выдумка по-прежнему отклоняется.
    """
    llm = FakeLLM(responses=[
        evidence_response(call("invest_get_orderbook", {"instrumentId": "SBER_TQBR", "depth": 50})),
        FakeLLMResponse(
            content="В очереди около 22,5 млн лотов, лучшая цена 64,98 ₽ — данные песочницы нетипичны.",
            ttft_ms=10.0,
        ),
    ])
    executor = Executor({
        "invest_get_orderbook": {"bids": [{"price": "64.9825", "quantity": "22526854.0"}]}
    })

    result = await run_investigation(llm, executor, PAYLOAD, ANOMALIES)

    assert result.degraded is False, f"округление сочли выдумкой: {result.invented_numbers}"
    assert "22,5 млн" in result.text
