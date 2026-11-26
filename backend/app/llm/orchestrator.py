# START_MODULE_CONTRACT
#   PURPOSE: Ограниченный цикл «план → инструменты → текст»: модель выбирает read-only инструменты,
#     код исполняет их и проверяет, что в тексте нет чисел вне расчёта.
#   SCOPE: Системная инструкция, каталог инструментов, лимиты вызовов, исполнение через переданный
#     исполнитель, проверка чисел, шаблонный фолбэк и источники.
#     Транспорт модели — в M-LLM-CLIENT, доступ к MCP — в M-MCP-CLIENT.
#   DEPENDS: M-LLM-CLIENT
#   LINKS: M-LLM-ORCHESTRATOR, V-M-LLM-ORCHESTRATOR
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   NarrativeResult - текст карточки, признак деградации, источники и метрики времени
#   ToolResult - результат вызова инструмента: данные и признак попадания в кеш
#   ToolExecutor - тип исполнителя инструмента, передаваемого в цикл
#   MAX_MODEL_CALLS - предел обращений к модели за один текст
#   MAX_TOOL_CALLS_PER_CALL - предел вызовов инструментов в одном ответе модели
#   SYSTEM_PROMPT - системная инструкция оркестратора
#   NUMBER_PATTERN - шаблон числа в тексте для сверки с расчётом
#   log - логгер оркестратора: отказ инструмента, отказ модели, отклонённые числа
#   numbers_in_text - нормализованные числа, которые видит клиент
#   numbers_in_payload - все числа, которые есть в ответе расчёта
#   template_text - детерминированный текст без модели
#   run_narrative - собрать текст карточки: план, инструменты, проверка чисел
# END_MODULE_MAP
"""Оркестратор текста карточки.

Числа считает код: оркестратор получает уже готовый ответ расчёта и может только ссылаться на него
текстом. Числа из текста сверяются с ответом расчёта, и любой текст с числом вне расчёта
отбрасывается целиком в пользу шаблона. Цикл ограничен, повторов нет: при любой ошибке — шаблон.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog

from app.llm.catalog import CatalogError, catalog_declarations, validate_call
from app.llm.client import LLMError, LLMResponse

log = structlog.get_logger("llm.orchestrator")

# Предел обращений к модели: план, при необходимости текст после результатов, и ещё один на дозапрос.
MAX_MODEL_CALLS = 3
# Предел вызовов инструментов в одном ответе: защита от «пачки» вызовов в одном ходе.
MAX_TOOL_CALLS_PER_CALL = 8

SYSTEM_PROMPT = (
    "Ты объясняешь клиенту брокера последствия уже посчитанной заявки.\n"
    "Правила, которые нельзя нарушать:\n"
    "1. Все числа уже посчитаны кодом и переданы тебе. Не считай ничего сам: ни проценты, ни рубли,\n"
    "   ни базисные пункты, ни доли. Используй только те числа, которые есть в переданных данных.\n"
    "2. Если нужных данных не хватает, вызови доступный инструмент из списка. Если инструмент вернул\n"
    "   ошибку, не вызывай его повторно с теми же аргументами: объясни текстом то, что известно.\n"
    "3. Пиши по-русски, три-четыре предложения, без советов и оценок: только последствия заявки.\n"
    "4. Не предлагай купить, продать, подождать или изменить заявку.\n"
    "Ответ — только текст, без разметки и без списка использованных чисел."
)

# Числа в тексте и в расчёте сравниваются в нормализованном виде: «1 234,50» и «1234.5» — одно число.
NUMBER_PATTERN = re.compile(r"\d[\d\s]*(?:[.,]\d+)?")


@dataclass(frozen=True)
class ToolResult:
    """Результат инструмента: данные и признак того, что ответ взят из кеша."""

    data: Any = None
    cached: bool = False


ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[ToolResult]]


@dataclass
class NarrativeResult:
    """Текст карточки и всё, что нужно для проверки: источники, деградация, метрики."""

    text: str
    degraded: bool
    sources: list[dict[str, Any]] = field(default_factory=list)
    ttft_ms: float | None = None
    elapsed_ms: float | None = None
    model_calls: int = 0
    reason: str | None = None


def _normalise_number(raw: str) -> str:
    # Разделители разрядов бывают обычным пробелом, неразрывным и узким неразрывным:
    # снимаем любые пробельные символы, иначе «1 000» не совпадёт с «1000» из расчёта.
    cleaned = re.sub(r"\s+", "", raw).replace(",", ".")
    if "." in cleaned:
        cleaned = cleaned.rstrip("0").rstrip(".")
    return cleaned or "0"


def numbers_in_text(text: str) -> set[str]:
    """Числа, которые видит клиент: нормализованные, без знака и разделителей разрядов."""
    return {_normalise_number(match.group(0)) for match in NUMBER_PATTERN.finditer(text or "")}


def numbers_in_payload(payload: Any) -> set[str]:
    """Все числа, которые есть в ответе расчёта: любые вложенные значения."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            for value in node.values():
                walk(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                walk(value)
        elif isinstance(node, bool):
            return
        elif isinstance(node, (int, float)):
            found.add(_normalise_number(str(node)))
        elif isinstance(node, str):
            found.update(numbers_in_text(node))

    walk(payload)
    return found


def template_text(payload: Mapping[str, Any]) -> str:
    """Детерминированный текст на случай, когда модель недоступна или её текст не прошёл проверку."""
    instrument = payload.get("instrument") or {}
    order = payload.get("order") or {}
    execution = payload.get("execution") or {}
    alternative = payload.get("alternative") or {}

    ticker = instrument.get("ticker") or "бумага"
    direction = "покупка" if order.get("direction") == "buy" else "продажа"
    quantity = order.get("quantity")
    parts = [f"Заявка: {direction} {quantity} лотов {ticker}."]
    if execution.get("totalBps") is not None:
        parts.append(f"Издержки исполнения как есть: {execution.get('totalBps')} б.п.")
    if alternative.get("price"):
        parts.append(
            f"Альтернативная цена {alternative.get('price')}, ожидаемая стоимость "
            f"{alternative.get('expectedCostBps')} б.п."
        )
        if alternative.get("queueAheadLots") is not None:
            parts.append(
                f"В стакане по этой цене {alternative.get('queueAheadLots')} лотов, "
                f"до цены рынку пройти {alternative.get('volumeToPriceLots')} лотов."
            )
    parts.append("Это расчёт на момент проверки, без оценки будущего.")
    return " ".join(parts)


def _sources_entry(tool: str, cached: bool) -> dict[str, Any]:
    return {
        "tool": tool,
        "at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "cached": cached,
    }


def _tool_message(call_id: str, name: str, content: Any) -> dict[str, Any]:
    return {
        "role": "tool",
        "tool_call_id": call_id,
        "name": name,
        "content": json.dumps(content, ensure_ascii=False, default=str),
    }


def _order_message(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "role": "user",
        "content": (
            "Данные расчёта (единственный источник чисел), JSON:\n"
            + json.dumps(payload, ensure_ascii=False, default=str)
        ),
    }


# START_CONTRACT: run_narrative
#   PURPOSE: Собрать текст карточки: план вызовов, исполнение выбранных инструментов, текст и проверка.
#   INPUTS: { llm: клиент с complete(), call_tool: исполнитель инструмента,
#             payload: Mapping - ответ расчёта, available_tools: Sequence[str] | None - имена для модели }
#   OUTPUTS: { NarrativeResult - текст, деградация, источники, время до первого токена, число обращений }
#   SIDE_EFFECTS: [вызовы модели, вызовы инструментов через переданный исполнитель]
# END_CONTRACT: run_narrative
async def run_narrative(
    llm: Any,
    call_tool: ToolExecutor,
    payload: Mapping[str, Any],
    available_tools: Sequence[str] | None = None,
) -> NarrativeResult:
    started = time.monotonic()
    if llm is None:
        # Модель не настроена: это штатный путь, карточка собирается шаблоном.
        return NarrativeResult(
            text=template_text(payload),
            degraded=True,
            elapsed_ms=0.0,
            reason="disabled",
        )
    sources: list[dict[str, Any]] = []
    allowed_numbers = numbers_in_payload(payload)
    tools = catalog_declarations()
    if available_tools is not None:
        tools = [
            declaration
            for declaration in tools
            if declaration["function"]["name"] in set(available_tools)
        ]

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        _order_message(payload),
    ]
    executed: set[str] = set()
    model_calls = 0
    ttft_ms: float | None = None
    last_text: str | None = None

    try:
        while model_calls < MAX_MODEL_CALLS:
            model_calls += 1
            response: LLMResponse = await llm.complete(
                messages,
                tools=tools or None,
                options={"reasoning": {"enabled": False}, "max_tokens": 400},
                stream=True,
            )
            if ttft_ms is None:
                ttft_ms = response.ttft_ms

            if not response.tool_calls:
                last_text = response.content
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": response.content or "",
                    "tool_calls": response.tool_calls,
                }
            )
            for call in response.tool_calls[:MAX_TOOL_CALLS_PER_CALL]:
                name = str((call.get("function") or {}).get("name") or "")
                arguments = (call.get("function") or {}).get("arguments")
                call_id = str(call.get("id") or "")
                signature = f"{name}:{json.dumps(arguments, sort_keys=True, default=str)}"
                if signature in executed:
                    messages.append(
                        _tool_message(call_id, name, {"error": "Этот вызов уже сделан"})
                    )
                    continue
                try:
                    checked = validate_call(name, arguments)
                except CatalogError as error:
                    sources.append(_sources_entry(name or "unknown", False))
                    messages.append(_tool_message(call_id, name, {"error": str(error)}))
                    continue
                executed.add(signature)
                try:
                    result = await call_tool(name, checked)
                except Exception as error:  # noqa: BLE001 - ошибка инструмента уходит модели текстом
                    sources.append(_sources_entry(name, False))
                    log.warning("orchestrator_tool_error", tool=name, error=str(error)[:200])
                    messages.append(
                        _tool_message(call_id, name, {"error": f"Инструмент вернул ошибку: {error}"})
                    )
                    continue
                sources.append(_sources_entry(name, result.cached))
                messages.append(_tool_message(call_id, name, result.data))
    except LLMError as error:
        log.warning("orchestrator_model_error", kind=type(error).__name__)
        return NarrativeResult(
            text=template_text(payload),
            degraded=True,
            sources=sources,
            ttft_ms=ttft_ms,
            elapsed_ms=(time.monotonic() - started) * 1000,
            model_calls=model_calls,
            reason=f"model:{type(error).__name__}",
        )
    except Exception as error:  # noqa: BLE001 - текст карточки не должен падать из-за клиента модели
        log.warning("orchestrator_unexpected_error", kind=type(error).__name__)
        return NarrativeResult(
            text=template_text(payload),
            degraded=True,
            sources=sources,
            ttft_ms=ttft_ms,
            elapsed_ms=(time.monotonic() - started) * 1000,
            model_calls=model_calls,
            reason=f"unexpected:{type(error).__name__}",
        )

    text = (last_text or "").strip()
    if not text:
        return NarrativeResult(
            text=template_text(payload),
            degraded=True,
            sources=sources,
            ttft_ms=ttft_ms,
            elapsed_ms=(time.monotonic() - started) * 1000,
            model_calls=model_calls,
            reason="empty",
        )

    invented = sorted(numbers_in_text(text) - allowed_numbers)
    if invented:
        log.warning("orchestrator_numbers_rejected", numbers=invented[:5])
        return NarrativeResult(
            text=template_text(payload),
            degraded=True,
            sources=sources,
            ttft_ms=ttft_ms,
            elapsed_ms=(time.monotonic() - started) * 1000,
            model_calls=model_calls,
            reason="numbers",
        )

    return NarrativeResult(
        text=text,
        degraded=False,
        sources=sources,
        ttft_ms=ttft_ms,
        elapsed_ms=(time.monotonic() - started) * 1000,
        model_calls=model_calls,
    )
