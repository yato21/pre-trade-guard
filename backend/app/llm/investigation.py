# START_MODULE_CONTRACT
#   PURPOSE: Расследование аномалии: модель собирает доказательства из read-only инструментов MCP,
#     затем отдельным обращением пишет объяснение, а код сверяет числа и упоминания бумаг.
#   SCOPE: Системные инструкции двух фаз, бюджет вызовов, пакет доказательств, верификатор.
#     Транспорт модели — в M-LLM-CLIENT, каталог — в M-LLM-CATALOG, доступ к MCP — у вызывающего.
#   DEPENDS: M-LLM-CLIENT, M-LLM-CATALOG
#   LINKS: M-INVESTIGATION, V-M-INVESTIGATION
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   ToolEvidence - доказательство: инструмент, время, аргументы, краткое описание и содержимое
#   InvestigationResult - объяснение, признак деградации, причина, доказательства и метрики
#   ToolExecutor - тип исполнителя инструмента
#   MAX_INVESTIGATION_TOOL_CALLS - предел вызовов инструментов за расследование
#   MAX_INVESTIGATION_MODEL_CALLS - предел обращений к модели: сбор и письмо
#   INVESTIGATION_TIMEOUT_SECONDS - общий таймаут расследования
#   EVIDENCE_CONTENT_LIMIT - предел символов содержимого одного доказательства
#   INVESTIGATION_PROMPT - системная инструкция фазы сбора доказательств
#   WRITER_PROMPT - системная инструкция фазы письма
#   TICKER_PATTERN - шаблон тикера в тексте для сверки с пакетом доказательств
#   TICKER_STOPLIST - сокращения и термины, которые не считаются тикерами
#   template_explanation - шаблон с перечнем проверенного при отклонённом тексте
#   TOOL_LABELS - человеческие названия инструментов для фактов и шаблона
#   LIST_UNITS - человеческие единицы для списков в ответах инструментов
#   tool_label - название инструмента для клиента
#   collect_evidence - фаза сбора доказательств с tool_choice required
#   write_explanation - фаза письма отдельным обращением без инструментов
#   log - логгер расследования
#   run_investigation - провести расследование аномалии
# END_MODULE_MAP
"""Расследование аномалии: доказательства, объяснение и проверка.

Фазы разделены намеренно. Сбор доказательств идёт с tool_choice required: задача фазы — добыть
данные, а не написать текст. Письмо — отдельное обращение без инструментов, чтобы модель не
пересказывала сам факт аномалии, а опиралась на добытые свидетельства. Числа текста сверяются
с расчётом и с ответами инструментов, упоминания бумаг — только с пакетом доказательств.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Iterable, Mapping

import structlog

from app.llm.catalog import (
    CatalogError,
    INVESTIGATION_TOOLS,
    inject_context_arguments,
    investigation_declarations,
    validate_investigation_call,
)
from app.llm.orchestrator import (
    ToolResult,
    derived_numbers,
    numbers_in_payload,
    numbers_in_text,
    project_payload,
)

log = structlog.get_logger("llm.investigation")

MAX_INVESTIGATION_TOOL_CALLS = 4
MAX_INVESTIGATION_MODEL_CALLS = 2
INVESTIGATION_TIMEOUT_SECONDS = 10.0
EVIDENCE_CONTENT_LIMIT = 4000

TICKER_PATTERN = re.compile(r"\b[A-Z]{2,6}\b")
TICKER_STOPLIST = frozenset(
    {"API", "IPO", "ETF", "RUB", "USD", "EUR", "ГО", "ЦБ", "VWAP", "RSI", "MACD", "EMA", "SMA", "MM", "EOD", "IV", "OI"}
)

INVESTIGATION_PROMPT = """Ты собираешь доказательства, почему заявка попала в аномалию.

Правила:
1. Ответа в данных расчёта нет: причину надо найти в инструментах. Вызови от одного до
   четырёх инструментов, которые проверяют гипотезу — окно цен, последние сделки, режим торгов,
   события, новости, сектор, фундаментал, состояние счёта или другую бумагу.
2. Если гипотеза про связь с другой бумагой, сначала найди её инструментом поиска, потом смотри
   её окно или новости.
3. Окно данных бери вокруг момента проверки: последние часы, максимум — дни. Старые окна
   (прошлые месяцы и годы) причину сегодняшней аномалии не объясняют.
4. Не повторяй один и тот же вызов. Если инструмент вернул ошибку, не вызывай его снова.
5. Ничего не вычисляй и не придумывай: только запрашивай данные.
6. Не пиши текст ответа: ты собираешь доказательства, объяснение пишет отдельный шаг.
"""

WRITER_PROMPT = """Ты объясняешь причину аномалии заявки, опираясь только на доказательства и расчёт.

Правила:
1. Используй только числа из расчёта, из блока готовых чисел и из ответов инструментов, копируя
   их точно. Не считай сам: ни процентов, ни рублей, ни разницы дней, ни отношений.
   Запрещены формулировки вида «в 2 раза шире», «на 15% дешевле», «через 12 дней», если такого
   числа нет в данных: назови сами значения («спред 21.13 б.п. при обычном ходе 7.1 б.п.»).
2. Утверждай связь с другой бумагой только если её данные есть в доказательствах. Иначе пиши
   как возможную связь, а не как факт.
3. Три—пять предложений. Только русский язык, тикеры из данных.
   Не называй виды аномалий (spread_skew и подобные), имена полей (usual_hop, threshold) и
   инструменты (invest_get_...): переводи всё это на человеческий язык. Не пиши «флаг»,
   «утверждение», «уточнение» — пиши, что произошло и на чём это основано.
4. Называй бумаги тикером из доказательств, а не названием из памяти. Даты бери из доказательств
   и не называй окно старше момента проверки.
5. Никаких советов, прогнозов и оценок вероятности. Только что произошло и что это значит
   для исполнения заявки.
"""

ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolEvidence:
    """Одно доказательство: что запросили и что вернулось."""

    tool: str
    at: str
    arguments: Mapping[str, Any]
    summary: str
    content: str


@dataclass
class InvestigationResult:
    """Результат расследования: объяснение, деградация, доказательства и метрики."""

    text: str
    degraded: bool
    evidence: tuple[ToolEvidence, ...] = ()
    sources: tuple[Mapping[str, Any], ...] = ()
    model_calls: int = 0
    ttft_ms: float | None = None
    elapsed_ms: float = 0.0
    reason: str | None = None
    invented_numbers: list[str] = field(default_factory=list)
    unknown_tickers: list[str] = field(default_factory=list)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _bounded(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= EVIDENCE_CONTENT_LIMIT else text[:EVIDENCE_CONTENT_LIMIT] + "…"


# Человеческие названия инструментов: их видит клиент в фактах и в шаблоне деградации.
TOOL_LABELS: dict[str, str] = {
    "invest_get_candles": "свечи",
    "invest_get_orderbook": "стакан",
    "invest_get_last_trades": "последние сделки",
    "invest_get_trading_statuses": "торговый статус",
    "invest_get_trading_schedule": "расписание торгов",
    "invest_get_tech_analysis": "технический анализ",
    "invest_get_share_dividends": "дивиденды",
    "invest_get_bond_events": "события облигации",
    "invest_get_bond_accrued": "накопленный купон",
    "invest_get_risk_rates": "ставки риска",
    "invest_get_news": "новости",
    "invest_get_brand": "бренд",
    "invest_get_asset_fundamentals": "фундаментальные показатели",
    "invest_get_insider_deals": "сделки инсайдеров",
    "invest_find_instrument": "поиск бумаги",
    "invest_list_bonds": "список облигаций",
    "invest_get_portfolio": "портфель",
    "invest_get_orders": "заявки счёта",
    "invest_get_broker_account_margin": "маржа счёта",
}


# START_CONTRACT: tool_label
#   PURPOSE: Человеческое название инструмента для фактов и шаблона; неизвестный остаётся как есть.
#   INPUTS: { tool: str - имя инструмента MCP }
#   OUTPUTS: { str - название для клиента }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: tool_label
def tool_label(tool: str) -> str:
    """Название инструмента для клиента; неизвестный инструмент остаётся как есть."""
    return TOOL_LABELS.get(tool, tool)


# Человеческие единицы для списков в ответах инструментов: клиент видит «сделок 3», а не имена полей.
LIST_UNITS: dict[str, str] = {
    "trades": "сделок",
    "items": "записей",
    "candles": "свечей",
    "positions": "позиций",
    "tradingStatuses": "статусов",
    "dividends": "дивидендов",
    "events": "событий",
    "insiderDeals": "сделок инсайдеров",
    "news": "новостей",
}


def _summary(tool: str, data: Any) -> str:
    """Короткое описание доказательства для карточки: без разбора формы ответа."""
    label = tool_label(tool)
    if isinstance(data, Mapping):
        if "bids" in data or "asks" in data:
            bids = len(data.get("bids") or [])
            asks = len(data.get("asks") or [])
            return f"{label}: уровней покупки {bids}, продажи {asks}"
        for key, unit in LIST_UNITS.items():
            value = data.get(key)
            if isinstance(value, list):
                # Пустой список — тоже факт: «сделок 0» лучше, чем перечисление полей.
                return f"{label}: {unit} {len(value)}"
        # Если в ответе есть список записей (сделки, события, бумаги) — называем их количество,
        # а не имена полей: клиенту важно, сколько данных пришло, а не как они названы.
        for key, value in data.items():
            if isinstance(value, list) and value:
                return f"{label}: записей {len(value)}"
        # Имена полей клиенту ничего не говорят: честнее сказать, что данные получены.
        return f"{label}: данные получены"
    if isinstance(data, list):
        return f"{label}: записей {len(data)}"
    return f"{label}: получены данные"


def _sources_entry(tool: str, cached: bool, error: bool = False) -> dict[str, Any]:
    return {"tool": tool, "at": _now(), "cached": cached, "error": error}


def _analysis_message(
    payload: Mapping[str, Any],
    anomalies: Iterable[Mapping[str, Any]],
    account_id: str | None = None,
) -> str:
    parts = ["Аномалии заявки (JSON):\n" + json.dumps(list(anomalies), ensure_ascii=False)]
    # Человеческие числа считает код: издержки, комиссия, проскальзывание, сумма заявки. Модели
    # незачем считать их самой, а значит и незачем отклоняться от данных.
    derived = derived_numbers(payload)
    if derived:
        parts.append("Готовые числа (посчитаны кодом, можно цитировать):\n" + json.dumps(derived, ensure_ascii=False))
    if account_id:
        # Идентификатор счёта модели не показываем: код подставит его в аргументы инструментов.
        # Иначе модель цитирует цифры UUID, и текст справедливо отклоняется проверкой чисел.
        parts.append("Инструменты счёта привязаны к счёту заявки: accountId не указывай, он подставится.")
    parts.append(
        "Данные расчёта (JSON):\n"
        + json.dumps(project_payload(payload), ensure_ascii=False, default=str)
    )
    return "\n\n".join(parts)


def _evidence_message(evidence: Iterable[ToolEvidence]) -> str:
    parts = []
    for item in evidence:
        parts.append(
            f"Инструмент {item.tool}, время {item.at}, аргументы {json.dumps(item.arguments, ensure_ascii=False)}:\n"
            + item.content
        )
    return "\n\n".join(parts) if parts else "Доказательств не собрано."


# START_CONTRACT: collect_evidence
#   PURPOSE: Фаза сбора: модель с tool_choice required выбирает инструменты, код исполняет их и
#     складывает ответы в пакет доказательств.
#   INPUTS: { llm: клиент с complete(), call_tool: исполнитель, payload: ответ расчёта,
#             anomalies: список аномалий, available_tools: Sequence[str] | None,
#             account_id: str | None - счёт заявки для инструментов счёта }
#   OUTPUTS: { tuple[list[ToolEvidence], list[dict], int, float | None] - пакет, источники,
#             число обращений к модели и время до первого токена }
#   SIDE_EFFECTS: [вызовы модели и инструментов]
# END_CONTRACT: collect_evidence
async def collect_evidence(
    llm: Any,
    call_tool: ToolExecutor,
    payload: Mapping[str, Any],
    anomalies: Iterable[Mapping[str, Any]],
    available_tools: Iterable[str] | None = None,
    account_id: str | None = None,
) -> tuple[list[ToolEvidence], list[dict[str, Any]], int, float | None]:
    evidence: list[ToolEvidence] = []
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    tools = investigation_declarations()
    allowed_names = set(available_tools) if available_tools is not None else None
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": INVESTIGATION_PROMPT},
        {"role": "user", "content": _analysis_message(payload, anomalies, account_id)},
    ]
    model_calls = 0
    ttft_ms: float | None = None

    response = await llm.complete(
        messages,
        tools=tools,
        options={
            "tool_choice": "required",
            "reasoning": {"enabled": False},
            "max_tokens": 400,
        },
        stream=True,
    )
    model_calls += 1
    ttft_ms = response.ttft_ms

    attempts = 0
    for call in response.tool_calls:
        # Бюджет считает попытки, а не только успехи: иначе отказы обходят предел.
        if attempts >= MAX_INVESTIGATION_TOOL_CALLS:
            break
        attempts += 1
        name = str((call.get("function") or {}).get("name") or "")
        arguments = (call.get("function") or {}).get("arguments") or {}
        call_id = str(call.get("id") or "")
        signature = f"{name}:{json.dumps(arguments, sort_keys=True, default=str)}"
        if signature in seen:
            continue
        seen.add(signature)
        if allowed_names is not None and name not in allowed_names:
            sources.append(_sources_entry(name or "unknown", False, error=True))
            continue
        try:
            parsed = validate_investigation_call(
                name, inject_context_arguments(name, arguments, account_id)
            )
            result = await call_tool(name, parsed)
        except CatalogError as error:
            sources.append(_sources_entry(name or "unknown", False, error=True))
            # Отказ попадает в пакет: писатель увидит его и скажет, что данные недоступны,
            # вместо того чтобы выдумывать причину.
            evidence.append(
                ToolEvidence(
                    tool=name or "unknown",
                    at=_now(),
                    arguments={},
                    summary=f"{tool_label(name) if name else 'инструмент'}: вызов отклонён каталогом",
                    content=_bounded({"error": str(error)}),
                )
            )
            log.warning("investigation_call_rejected", tool=name, error=str(error)[:200])
            continue
        except Exception as error:  # noqa: BLE001 - отказ инструмента виден писателю
            sources.append(_sources_entry(name or "unknown", False, error=True))
            evidence.append(
                ToolEvidence(
                    tool=name or "unknown",
                    at=_now(),
                    arguments=dict(arguments) if isinstance(arguments, Mapping) else {},
                    summary=f"{tool_label(name) if name else 'инструмент'}: ошибка вызова",
                    content=_bounded({"error": str(error)}),
                )
            )
            log.warning("investigation_tool_error", tool=name, error=str(error)[:200])
            continue

        item = ToolEvidence(
            tool=name,
            at=_now(),
            arguments=parsed,
            summary=_summary(name, result.data),
            content=_bounded(result.data),
        )
        evidence.append(item)
        sources.append(_sources_entry(name, result.cached))
        messages.append({"role": "assistant", "tool_calls": [call]})
        messages.append({"role": "tool", "tool_call_id": call_id, "content": item.content})

    return evidence, sources, model_calls, ttft_ms


# START_CONTRACT: write_explanation
#   PURPOSE: Фаза письма: отдельное обращение без инструментов, только по доказательствам и расчёту.
#   INPUTS: { llm: клиент, payload: ответ расчёта, anomalies: список аномалий,
#             evidence: пакет доказательств }
#   OUTPUTS: { tuple[str | None, float | None] - текст и время до первого токена }
#   SIDE_EFFECTS: [вызов модели]
# END_CONTRACT: write_explanation
async def write_explanation(
    llm: Any,
    payload: Mapping[str, Any],
    anomalies: Iterable[Mapping[str, Any]],
    evidence: Iterable[ToolEvidence],
    account_id: str | None = None,
) -> tuple[str | None, float | None]:
    messages = [
        {"role": "system", "content": WRITER_PROMPT},
        {
            "role": "user",
            "content": (
                _analysis_message(payload, anomalies, account_id)
                + "\n\nДоказательства из инструментов:\n"
                + _evidence_message(evidence)
            ),
        },
    ]
    response = await llm.complete(
        messages,
        options={"reasoning": {"enabled": False}, "max_tokens": 400},
        stream=True,
    )
    text = (response.content or "").strip()
    return (text or None), response.ttft_ms


# START_CONTRACT: template_explanation
#   PURPOSE: Шаблон при отклонённом тексте: перечислить проверенное и честно сказать, что причина
#     не установлена, вместо пустой строки.
#   INPUTS: { evidence: пакет доказательств }
#   OUTPUTS: { str - текст шаблона }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: template_explanation
def template_explanation(evidence: Iterable[ToolEvidence]) -> str:
    items = list(evidence)
    if not items:
        return "Проверка причин не завершена: данные не получены."
    checked = "; ".join(item.summary for item in items)
    return f"Проверено: {checked}. Причина не установлена."


def _evidence_numbers(evidence: Iterable[ToolEvidence]) -> set[str]:
    found: set[str] = set()
    for item in evidence:
        found |= numbers_in_text(item.content)
    return found


def _known_tickers(payload: Mapping[str, Any], evidence: Iterable[ToolEvidence]) -> set[str]:
    known: set[str] = set()
    instrument = payload.get("instrument")
    if isinstance(instrument, Mapping) and instrument.get("ticker"):
        known.add(str(instrument["ticker"]).upper())
    for item in evidence:
        for ticker in re.findall(r'"ticker"\s*:\s*"([A-Za-z0-9]{2,10})"', item.content):
            known.add(ticker.upper())
    return known


# START_CONTRACT: run_investigation
#   PURPOSE: Провести расследование аномалии: доказательства, объяснение, проверка чисел и бумаг.
#   INPUTS: { llm: клиент, call_tool: исполнитель, payload: ответ расчёта,
#             anomalies: список аномалий, available_tools: имена для модели }
#   OUTPUTS: { InvestigationResult - текст, деградация, доказательства, источники, метрики }
#   SIDE_EFFECTS: [вызовы модели и инструментов]
# END_CONTRACT: run_investigation
async def run_investigation(
    llm: Any,
    call_tool: ToolExecutor,
    payload: Mapping[str, Any],
    anomalies: Iterable[Mapping[str, Any]],
    available_tools: Iterable[str] | None = None,
    account_id: str | None = None,
) -> InvestigationResult:
    started = time.monotonic()
    items = list(anomalies)
    if not items:
        return InvestigationResult(text="", degraded=False, reason=None, elapsed_ms=0.0)

    try:
        evidence, sources, model_calls, ttft_ms = await collect_evidence(
            llm, call_tool, payload, items, available_tools, account_id
        )
        if not evidence:
            return InvestigationResult(
                text="",
                degraded=True,
                sources=tuple(sources),
                model_calls=model_calls,
                ttft_ms=ttft_ms,
                elapsed_ms=(time.monotonic() - started) * 1000,
                reason="no_evidence",
            )

        text, write_ttft = await write_explanation(llm, payload, items, evidence, account_id)
        model_calls += 1
        total_ttft = write_ttft if write_ttft is not None else ttft_ms
        elapsed = (time.monotonic() - started) * 1000

        if not text:
            return InvestigationResult(
                text=template_explanation(evidence), degraded=True, evidence=tuple(evidence), sources=tuple(sources),
                model_calls=model_calls, ttft_ms=total_ttft, elapsed_ms=elapsed, reason="empty",
            )

        allowed = (
            numbers_in_payload(payload)
            | numbers_in_payload({"derived": derived_numbers(payload)})
            | _evidence_numbers(evidence)
        )
        invented = sorted(numbers_in_text(text) - allowed)
        known = _known_tickers(payload, evidence)
        unknown = sorted(
            ticker for ticker in set(TICKER_PATTERN.findall(text)) - TICKER_STOPLIST
            if ticker.upper() not in known
        )
        if invented or unknown:
            log.warning(
                "investigation_verification_failed",
                invented=invented[:5],
                unknown_tickers=unknown[:5],
            )
            return InvestigationResult(
                text=template_explanation(evidence), degraded=True, evidence=tuple(evidence), sources=tuple(sources),
                model_calls=model_calls, ttft_ms=total_ttft, elapsed_ms=elapsed,
                reason="numbers" if invented else "tickers",
                invented_numbers=invented,
                unknown_tickers=unknown,
            )

        return InvestigationResult(
            text=text,
            degraded=False,
            evidence=tuple(evidence),
            sources=tuple(sources),
            model_calls=model_calls,
            ttft_ms=total_ttft,
            elapsed_ms=elapsed,
        )
    except Exception as error:  # noqa: BLE001 - расследование не должно ронять карточку
        log.warning("investigation_unexpected_error", kind=type(error).__name__, detail=str(error)[:200])
        return InvestigationResult(
            text="",
            degraded=True,
            elapsed_ms=(time.monotonic() - started) * 1000,
            reason=f"unexpected:{type(error).__name__}",
        )
