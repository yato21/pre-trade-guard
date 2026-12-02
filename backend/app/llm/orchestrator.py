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
#   NarrativeResult - текст карточки, признак деградации, источники, метрики времени и отклонённые числа
#   ToolResult - результат вызова инструмента: данные и признак попадания в кеш
#   ToolExecutor - тип исполнителя инструмента, передаваемого в цикл
#   MAX_MODEL_CALLS - предел обращений к модели за один текст
#   MAX_TOOL_CALLS_PER_CALL - предел вызовов инструментов в одном ответе модели
#   SYSTEM_PROMPT - системная инструкция оркестратора для читателя без словаря
#   TOOLS_RULE - правило про вызов инструментов, добавляемое только при включённых инструментах
#   STYLE_EXAMPLE - пример стиля, а не шаблон ответа
#   MODEL_OPTIONS - опции вызова модели: без рассуждений и с коротким ответом
#   derived_numbers - человеческие числа от кода: разница цен, сумма заявки, издержки, комиссия, проскальзывание
#   NUMBER_PATTERN - шаблон числа в тексте для сверки с расчётом
#   META_KEYS - метаполя ответа, чьи цифры не считаются числами расчёта (включая имена инструментов)
#   MODEL_PAYLOAD_DROP - служебные поля ответа, которые модели не нужны
#   project_payload - проекция ответа для модели без повторов источников
#   UNFORMATTED_KEYS - поля проекции, которые нельзя переписывать в русскую запись
#   NUMBER - число в готовой фразе: не внутри идентификатора и не часть даты
#   DATETIME - дата-время внутри фразы
#   URL - ссылка внутри фразы: её цифры не суммы
#   ISO_OR_ID - значение, которое форматировать нельзя: дата, время, uuid, тикер с цифрами
#   GROUP - разделитель разрядов
#   format_number - десятичная запятая и разделитель разрядов у одного числа
#   format_prose - все числа в строке по-русски, остальное без изменений
#   format_money - сумма в рублях с копейками
#   format_bps - величина в базисных пунктах с двумя знаками
#   log - логгер оркестратора: отказ инструмента, отказ модели, отклонённые числа
#   allowed_with_roundings - разрешённые числа с округлениями и усечениями
#   numbers_in_text - нормализованные числа, которые видит клиент
#   numbers_in_payload - все числа, которые есть в ответе расчёта
#   template_text - детерминированный текст без модели
#   sources_entry - запись источника для карточки и расследования (общая с расследованием)
#   run_narrative - собрать текст карточки: план, инструменты, проверка чисел
# END_MODULE_MAP
"""Оркестратор текста карточки.

Числа считает код: оркестратор получает уже готовый ответ расчёта и может только ссылаться на него
текстом. Числа из текста сверяются с ответом расчёта, и любой текст с числом вне расчёта
отбрасывается целиком в пользу шаблона. Цикл ограничен, повторов нет: при любой ошибке — шаблон.
"""

from __future__ import annotations

import json
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import structlog

from app.clock import utc_now_iso
from app.execution.is_cost import order_notional
from app.scalars import BPS

from app.llm.catalog import (
    CatalogError,
    catalog_declarations,
    inject_context_arguments,
    validate_call,
)
from app.llm.client import LLMError, LLMResponse

log = structlog.get_logger("llm.orchestrator")

# Предел обращений к модели: план, при необходимости текст после результатов, и ещё один на дозапрос.
MAX_MODEL_CALLS = 3
# Предел вызовов инструментов в одном ответе: защита от «пачки» вызовов в одном ходе.
MAX_TOOL_CALLS_PER_CALL = 8
# Опции вызова модели одни на оба цикла: рассуждения выключены, ответ короткий. Иначе один и тот же
# вызов в оркестраторе и в расследовании расходился бы настройками.
MODEL_OPTIONS: dict[str, Any] = {"reasoning": {"enabled": False}, "max_tokens": 400}

SYSTEM_PROMPT = (
    "Ты пишешь короткую реплику к заявке в брокерском приложении: клиент уже собрал заявку, и ты\n"
    "объясняешь её последствия так, как объяснил бы внимательный брокер — одной мыслью и без канцелярита.\n"
    "Что нельзя нарушать:\n"
    "1. Числа бери только из данных расчёта, включая готовые формулировки и сообщения проверок. Не считай\n"
    "   сам, не округляй по-своему и не переводи одну величину в другую. Величину, помеченную как оценка,\n"
    "   называй словом «примерно».\n"
    "2. Пиши числа по-русски: десятичная запятая, разряды через пробел, сумма — с «₽»: «300 200,00 ₽».\n"
    "   Проценты — «%», базисные пункты — «б.п.»; расшифруй их один раз, только если они есть в тексте.\n"
    "3. Начни с того, что произойдёт с заявкой и сколько за неё заплатите в рублях. Затем — главное последствие\n"
    "   (цена или риск), затем — что осталось непроверенным. Обороты «по итогам расчёта», «в результате\n"
    "   проверки», «стоимость заявки» и «исполнение как есть» не используй: это язык выгрузки.\n"
    "4. Никаких служебных имён: не «объём покрытия 0,5», а «исполнится примерно наполовину»; не\n"
    "   «уровень достаточности 3,2», а «обеспечения хватает с запасом» — и назови порог словами.\n"
    "5. Один абзац, три-четыре предложения. Без списков, заголовков, разметки и переносов строк.\n"
    "6. По-русски; латиницей — только тикер бумаги. Не называй имена полей и внутренние идентификаторы.\n"
    "   Английские слова из данных переводи: не «ставка long», а «ставка для длинной позиции».\n"
    "7. Если чего-то не хватает, скажи прямо чего: «вероятность исполнения не рассчитана — нет минутных\n"
    "   свечей». Если значение вырожденное, скажи, что данные портфеля или песочницы не отражают обычную\n"
    "   ситуацию.\n"
    "8. Никаких советов, прогнозов и оценок вероятности сверх данных: только последствия заявки.\n"
    "9. Один раз упомяни, что это расчёт на момент проверки.\n"
    "Ответ — только текст, без разметки и без списка использованных чисел."
)

# Правило про инструменты добавляется только когда инструменты действительно переданы.
TOOLS_RULE = (
    "\n9. Если нужных данных не хватает и у тебя есть инструменты, вызови подходящий из списка.\n"
    "   Если инструмент вернул ошибку, не вызывай его повторно с теми же аргументами.\n"
)

STYLE_EXAMPLE = (
    "\nПример стиля (не шаблон, а образец тона и плотности):\n"
    "«Покупаете 20 лотов SBER примерно за 60 040,00 ₽ — заявка закрывается полностью по средней цене "
    "300,26 ₽. Издержки 75,45 ₽, это 0,13% суммы заявки, а доля бумаги после сделки 31,5% при пороге "
    "25% — выше нормы. Обеспечения хватает с запасом: 3,2 при пороге 2,0. Вероятность исполнения не "
    "посчитана — нет минутных свечей; всё это расчёт на момент проверки.»\n"
)

# Числа для модели пишутся по-русски: «300,15» и «300 200,00 ₽». Модель цитирует числа из
# ответа расчёта, а там они записаны машиной; точка в дробной части читается как техническая
# выгрузка. Форматирование не придумывает величин — меняется только запись посчитанного числа,
# поэтому проверка чисел остаётся строгой.
NUMBER = re.compile(r"(?<![\w.,-])([\u2212-]?\d+(?:[.,]\d+)?)(?!\w|[.,]\d)")
# Значение целиком — идентификатор, а не фраза: дата-время ISO, uuid, тикер или uid с цифрами.
# Форматировать такие значения нельзя, а вот числа внутри фразы («SU26238RMFS4: цена 300.15») — можно,
# поэтому проверка применяется только к значениям без пробелов (см. `_ru_strings`).
ISO_OR_ID = re.compile(
    r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?"
    r"|^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    r"|^[A-Za-z]+\d"
    r"|^[A-Za-z]{2,}\d[A-Za-z0-9]*$"
    r"|^\S+://",
    re.IGNORECASE,
)
# Даты, время и ссылки внутри фразы: их числа не трогаем вовсе — «03:00:00» и «/1234» не деньги.
DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?Z?)?")
URL = re.compile(r"\S+://\S+")
GROUP = "\u00a0"


def format_number(raw: str) -> str:
    """Записать число по-русски: запятая в дробной части и неразрывный пробел между разрядами."""
    text = raw.strip()
    if not text or ISO_OR_ID.search(text):
        return raw
    if "." not in text and "," not in text and text.startswith("0") and len(text) > 1:
        return raw
    try:
        value = Decimal(text.replace(",", ".").replace("\u2212", "-"))
    except (InvalidOperation, ValueError):
        return raw
    sign = "-" if value < 0 else ""
    value = abs(value)
    whole, _, fraction = format(value, "f").partition(".")
    # Год «2026» и другие короткие целые не группируем: «2 026» — уже не год. Разряды появляются
    # у длинных чисел и у сумм с копейками, где «1 500,00» читается как деньги, а не как число.
    grouped = whole
    if len(whole) >= 4 and (fraction or len(whole) >= 6):
        grouped = f"{int(whole):,}".replace(",", GROUP)
    if not fraction:
        return f"{sign}{grouped}"
    return f"{sign}{grouped},{fraction}"


def format_prose(text: str) -> str:
    """Переписать все числа в готовой фразе, не трогая даты, время и ссылки."""
    protected = [
        (match.start(), match.end())
        for pattern in (DATETIME, URL)
        for match in pattern.finditer(text)
    ]

    def inside(match: re.Match[str]) -> bool:
        return any(start <= match.start() and match.end() <= end for start, end in protected)

    def replace(match: re.Match[str]) -> str:
        if inside(match):
            return match.group(0)
        return format_number(match.group(1))

    return NUMBER.sub(replace, text)


def format_money(value: Decimal) -> str:
    """Сумма в рублях с копейками: «300 200,00 ₽»."""
    return f"{format_number(format(value.quantize(Decimal('0.01')), 'f'))} ₽"


def format_bps(value: Decimal) -> str:
    """Величина в базисных пунктах с двумя знаками: «1,67 б.п.»."""
    return f"{format_number(format(value.quantize(Decimal('0.01')), 'f'))} б.п."


# Числа в тексте и в расчёте сравниваются в нормализованном виде: «1 234,50» и «1234.5» — одно число.
# Разделитель разрядов — пробел между группами по три цифры: «1 000» это одно число,
# а «40 180» как два числа не разбирается. Знак захватываем, чтобы не терять минус.
NUMBER_PATTERN = re.compile(r"[-\u2212+]?\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?")
# Метаполя не участвуют в проверке: иначе «2026» из даты и цифры из UUID становятся законными.
META_KEYS = frozenset({"requestId", "latencyMs", "snapshotAt", "sources", "sourcesUsed", "warnings"})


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
    request_id: str | None = None
    # Числа из текста модели, которых нет в расчёте: нужны для разбора, в контракт не идут.
    invented_numbers: list[str] = field(default_factory=list)


def _normalise_number(raw: str) -> str:
    # Разделители разрядов бывают обычным пробелом, неразрывным и узким неразрывным.
    cleaned = re.sub(r"[ \u00a0\u202f]", "", raw.replace("\u2212", "-")).replace(",", ".")
    if "." in cleaned:
        cleaned = cleaned.rstrip("0").rstrip(".")
    # Знак не проверяем осознанно: ворота ловят выдуманные значения, а не путаницу знаков.
    # Проверка знака — отдельная задача качества текста, и в шаблоне она не решается.
    return cleaned.lstrip("-") or "0"


def allowed_with_roundings(numbers: set[str]) -> set[str]:
    """Разрешить округление и усечение законных чисел.

    Модель пишет «646,60» вместо «645,8» и «686» вместо «686,53»: это не выдумка, а
    читаемая форма того же расчёта. Проверка сравнивает строки на точное равенство,
    поэтому законные округления объявлялись выдумкой и карточка уходила в шаблон
    (живой замер 30.11: 28% таких отказов на неликвиде и фонде). Число, близкого к
    которому в расчёте нет вовсе, по-прежнему запрещено.
    """
    expanded = set(numbers)
    for raw in numbers:
        try:
            value = Decimal(raw)
        except (InvalidOperation, ValueError):
            continue
        for digits in range(0, 5):
            quantum = Decimal(1).scaleb(-digits)
            for mode in ("ROUND_HALF_UP", "ROUND_DOWN"):
                try:
                    rounded = value.quantize(quantum, rounding=mode)
                except InvalidOperation:
                    continue
                expanded.add(_normalise_number(format(rounded, "f")))
        # Грубое округление по значащим цифрам: «около 22,5 миллиона» — это два знака,
        # «около 20 миллионов» — один. Допускаем два и три знака (отклонение до 5%),
        # один знак оставляем запрещённым: это уже подмена числа, а не его форма.
        exponent = value.adjusted()
        for significant in (2, 3):
            quantum = Decimal(1).scaleb(exponent - significant + 1)
            try:
                rounded = value.quantize(quantum, rounding="ROUND_HALF_UP")
            except InvalidOperation:
                continue
            expanded.add(_normalise_number(format(rounded, "f")))
    return expanded


# Масштабные слова: модель пишет «20 миллионов лотов» вместо 22 526 854.
_SCALE_WORDS: tuple[tuple[str, int], ...] = (
    ("трлн", 12), ("триллион", 12),
    ("млрд", 9), ("миллиард", 9),
    ("млн", 6), ("миллион", 6),
    ("тыс", 3), ("тысяч", 3),
)


def numbers_in_text(text: str) -> set[str]:
    """Числа, которые видит клиент: нормализованные, без знака и разделителей разрядов.

    Масштабное слово после числа учитывается: «20 миллионов» — это 20 000 000, иначе
    законная оценка модели выглядела бы выдумкой (живой замер 30.11 на фонде).
    """
    found: set[str] = set()
    for match in NUMBER_PATTERN.finditer(text or ""):
        value = _normalise_number(match.group(0))
        tail = (text or "")[match.end():match.end() + 12].lstrip().lower()
        for word, power in _SCALE_WORDS:
            if tail.startswith(word):
                try:
                    scaled = Decimal(value) * Decimal(10) ** power
                except InvalidOperation:
                    break
                value = _normalise_number(format(scaled, "f"))
                break
        found.add(value)
    return found


def numbers_in_payload(payload: Any) -> set[str]:
    """Числа ответа расчёта без метаполей: идентификаторы и метки времени числа не разрешают."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                if key in META_KEYS:
                    continue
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
    direction = "Покупка" if order.get("direction") == "buy" else "Продажа"
    quantity = order.get("quantity")
    parts = [f"{direction} {quantity} лотов {ticker}."]
    order_value = _decimal(execution.get("orderValueRub"))
    if order_value is not None:
        parts.append(f"Сумма заявки — {format_money(order_value)}.")
    total_bps = (execution.get("is") or {}).get("totalBps")
    if total_bps is not None:
        parts.append(f"Издержки исполнения — {format_bps(Decimal(str(total_bps)))}")
    alt_price = _decimal(alternative.get("price"))
    alt_cost = _decimal(alternative.get("expectedCostBps"))
    if alt_price is not None and alt_cost is not None:
        parts.append(
            f"Альтернатива по {format_money(alt_price)} с ожидаемой стоимостью {format_bps(alt_cost)}"
        )
    parts.append("Это расчёт на момент проверки, без оценки будущего.")
    return " ".join(parts)


def sources_entry(tool: str, cached: bool, error: bool = False) -> dict[str, Any]:
    """Запись источника: отказ отличается от успешного вызова признаком ошибки.

    Единственный владелец формы записи: расследование импортирует её отсюда, чтобы метка времени
    и набор полей не разошлись между карточкой и фактами.
    """
    return {
        "tool": tool,
        "at": utc_now_iso(),
        "cached": cached,
        "error": error,
    }


def _tool_message(call_id: str, name: str, content: Any) -> dict[str, Any]:
    return {
        "role": "tool",
        "tool_call_id": call_id,
        "name": name,
        "content": json.dumps(content, ensure_ascii=False, default=str),
    }


# Служебные поля: идентификаторы, задержка и метка снимка не несут чисел расчёта и только тратят вход.
# Метки снимка нет в проекции осознанно: её цифры запрещены как числа расчёта, и модель,
# назвав время проверки, получала бы шаблон вместо текста.
MODEL_PAYLOAD_DROP = frozenset({"sources", "latencyMs", "requestId", "snapshotAt"})


# START_CONTRACT: project_payload
#   PURPOSE: Проекция ответа проверки для модели: флаги без повторов списка источников и один общий
#     список имён инструментов вместо шести копий с метками времени. Числа не меняются.
#   INPUTS: { payload: Mapping - ответ расчёта }
#   OUTPUTS: { dict - копия ответа для сообщения модели }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: project_payload
# Поля, которые нельзя переписывать в русскую запись: идентификаторы и время.
UNFORMATTED_KEYS = frozenset(
    {
        "requestId",
        "snapshotAt",
        "instrumentUid",
        "ticker",
        "classCode",
        "contractVersion",
        "eventId",
        "correlationId",
        "sessionId",
    }
)


def _ru_strings(value: Any, key: str | None = None) -> Any:
    """Переписать числа в строках проекции, не тронув идентификаторы и даты."""
    if isinstance(value, str):
        if key in UNFORMATTED_KEYS:
            return value
        # Идентификатор — значение без пробелов (тикер, uid, дата, ссылка): числа в нём не суммы.
        # Фразу с пробелами форматируем: «SU26238RMFS4: цена 300.15» — это текст, а не идентификатор.
        if " " not in value.strip() and ISO_OR_ID.search(value):
            return value
        return format_prose(value)
    if isinstance(value, list):
        return [_ru_strings(item, key) for item in value]
    if isinstance(value, Mapping):
        return {name: _ru_strings(item, name) for name, item in value.items()}
    return value


def project_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    # Копия, а не ссылки: проекция не должна менять исходный ответ, даже если её потом правят.
    projected = deepcopy(dict(payload))
    for key in MODEL_PAYLOAD_DROP:
        projected.pop(key, None)
    # Список источников нужен интерфейсу, а не тексту: имена инструментов — внутренние
    # идентификаторы, и модель тащила их в русскую фразу вместо тикера. Провенанс остаётся
    # в ответе контракта, модели нужны только числа.
    flags: list[Any] = []
    for flag in projected.get("flags") or []:
        if isinstance(flag, Mapping):
            flags.append({key: value for key, value in flag.items() if key != "sources"})
        else:
            flags.append(flag)
    projected["flags"] = flags
    # Модель цитирует числа из проекции, и в ответе расчёта они записаны машиной: «300.15».
    # В тексте клиент ждёт «300,15» — поэтому для модели числа переписаны по-русски.
    return _ru_strings(projected)


def _decimal(value: Any) -> Decimal | None:
    """Разобрать денежное значение из ответа проверки: строка с точкой или запятой."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).replace(",", ".").replace(" ", ""))
    except (InvalidOperation, ValueError):
        return None


# START_CONTRACT: derived_numbers
#   PURPOSE: Посчитать человеческие числа, которые модель только цитирует: разницу лучших цен в
#     рублях, сумму заявки и долю издержек от суммы. Арифметику делает код, а не модель.
#   INPUTS: { payload: Mapping - ответ проверки }
#   OUTPUTS: { dict - производные числа в виде строк или процентов }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: derived_numbers
def derived_numbers(payload: Mapping[str, Any]) -> dict[str, Any]:
    book = payload.get("book") if isinstance(payload.get("book"), Mapping) else {}
    order = payload.get("order") if isinstance(payload.get("order"), Mapping) else {}
    instrument = payload.get("instrument") if isinstance(payload.get("instrument"), Mapping) else {}
    execution = payload.get("execution") if isinstance(payload.get("execution"), Mapping) else {}
    is_block = execution.get("is") if isinstance(execution.get("is"), Mapping) else {}
    as_is = execution.get("asIs") if isinstance(execution.get("asIs"), Mapping) else {}

    derived: dict[str, Any] = {}
    best_bid = _decimal(book.get("bestBid"))
    best_ask = _decimal(book.get("bestAsk"))
    if best_bid is not None and best_ask is not None and best_ask > best_bid:
        spread = best_ask - best_bid
        derived["spreadRub"] = str(spread.quantize(Decimal("0.0001")).normalize())
        if spread >= 1:
            derived["spreadRubText"] = format_money(spread)
        else:
            derived["spreadRubText"] = f"{format_number(format((spread * 100).quantize(Decimal('0.1')), 'f'))} коп."

    lot_size = _decimal(instrument.get("lotSize"))
    # Цена заявки; для маркет-заявки цены нет — берём цену исполнения из расчёта, затем середину.
    price = _decimal(order.get("price")) or _decimal(as_is.get("vwap")) or _decimal(book.get("mid"))
    quantity = order.get("quantity")
    order_value: Decimal | None = None
    if lot_size is not None and price is not None and isinstance(quantity, int):
        order_value = order_notional(Decimal(quantity), lot_size, price).quantize(Decimal("0.01"))
        derived["orderValueRub"] = str(order_value)
        derived["orderValueRubText"] = format_money(order_value)
        if not order.get("price"):
            # У маркет-заявки цены нет: сумма — оценка по цене исполнения.
            derived["orderValueIsEstimate"] = True

    total_rub = _decimal(is_block.get("totalRub"))
    if total_rub is not None:
        derived["costRub"] = str(total_rub.quantize(Decimal("0.01")))
        derived["costRubText"] = format_money(total_rub)
        if order_value and order_value > 0:
            share = total_rub / order_value * Decimal(100)
            derived["costSharePercent"] = str(share.quantize(Decimal("0.01")))
    # Комиссия и проскальзывание отдельно: модель называет их чаще, чем общую сумму издержек.
    fees_bps = _decimal(is_block.get("feesBps"))
    if fees_bps is not None and order_value and order_value > 0:
        fees = (fees_bps / BPS * order_value).quantize(Decimal("0.01"))
        derived["feesRub"] = str(fees)
        derived["feesRubText"] = format_money(fees)
    # Большие величины модель норовит округлить до «миллионов»: даём готовую формулировку.
    alternative = payload.get("alternative") if isinstance(payload.get("alternative"), Mapping) else {}
    for key, label in (("queueAheadLots", "queueAheadLotsText"), ("volumeToPriceLots", "volumeToPriceLotsText")):
        raw_value = _decimal(alternative.get(key)) or _decimal(book.get(key))
        if raw_value is not None and raw_value >= 1000:
            millions = raw_value / Decimal(1000000)
            if millions >= 1:
                derived[label] = f"{millions.quantize(Decimal('0.1'))} млн лотов"
            else:
                thousands = raw_value / Decimal(1000)
                derived[label] = f"{thousands.quantize(Decimal('0.1'))} тыс. лотов"
    slippage_bps = _decimal(as_is.get("slippageBps"))
    if slippage_bps is not None and order_value and order_value > 0:
        slippage = (slippage_bps / BPS * order_value).quantize(Decimal("0.01"))
        derived["slippageRub"] = str(slippage)
        derived["slippageRubText"] = format_money(slippage)
    return derived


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
    account_id: str | None = None,
    on_delta: Callable[[str], Awaitable[None]] | None = None,
) -> NarrativeResult:
    started = time.monotonic()
    request_id = str(payload.get("requestId") or "") or None
    if llm is None:
        # Модель не настроена: это штатный путь, карточка собирается шаблоном.
        return NarrativeResult(
            text=template_text(payload),
            degraded=True,
            elapsed_ms=0.0,
            reason="disabled",
            request_id=request_id,
        )
    sources: list[dict[str, Any]] = []
    # Числа считаются только по ответу расчёта. Данные, которые модель добирает инструментами,
    # в набор не входят: иначе проверка разрешала бы любые числа, пришедшие извне расчёта.
    allowed_numbers = numbers_in_payload(payload)
    # Модель видит проекцию без повторов; проверка чисел и шаблон работают по полному ответу.
    model_payload = project_payload(payload)
    # Человеческие числа считает код: модель их цитирует, а не пересчитывает.
    derived = derived_numbers(payload)
    if derived:
        model_payload["derived"] = derived
        allowed_numbers = allowed_numbers | numbers_in_payload({"derived": derived})
    # Округления и усечения законных чисел тоже законны: модель пишет их для человека.
    allowed_numbers = allowed_with_roundings(allowed_numbers)
    tools: list[dict[str, Any]] = []
    if available_tools:
        names = set(available_tools or ())
        tools = [
            declaration
            for declaration in catalog_declarations()
            if declaration["function"]["name"] in names
        ]
    system_prompt = SYSTEM_PROMPT + (TOOLS_RULE if tools else "") + STYLE_EXAMPLE

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                "Данные расчёта (единственный источник чисел), JSON:\n"
                + json.dumps(model_payload, ensure_ascii=False, default=str)
            ),
        },
    ]
    executed: set[str] = set()
    model_calls = 0
    ttft_ms: float | None = None
    last_text: str | None = None

    try:
        while model_calls < MAX_MODEL_CALLS:
            model_calls += 1
            call_options: dict[str, Any] = {"options": dict(MODEL_OPTIONS), "stream": True}
            if on_delta is not None:
                # Двойники модели в тестах не знают про колбэк: передаём его только реальному клиенту.
                call_options["on_delta"] = on_delta
            response: LLMResponse = await llm.complete(messages, tools=tools or None, **call_options)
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
            for index, call in enumerate(response.tool_calls):
                name = str((call.get("function") or {}).get("name") or "")
                arguments = (call.get("function") or {}).get("arguments")
                call_id = str(call.get("id") or "")
                if index >= MAX_TOOL_CALLS_PER_CALL:
                    # На каждый вызов из ответа модели обязан быть ответ, иначе строгий
                    # провайдер отклонит следующий запрос как несогласованный.
                    messages.append(
                        _tool_message(call_id, name, {"error": "Слишком много вызовов в одном ответе"})
                    )
                    continue
                signature = f"{name}:{json.dumps(arguments, sort_keys=True, default=str)}"
                if signature in executed:
                    messages.append(
                        _tool_message(call_id, name, {"error": "Этот вызов уже сделан"})
                    )
                    continue
                try:
                    checked = validate_call(
                        name, inject_context_arguments(name, arguments, account_id)
                    )
                except CatalogError as error:
                    sources.append(sources_entry(name or "unknown", False, error=True))
                    messages.append(_tool_message(call_id, name, {"error": str(error)}))
                    continue
                executed.add(signature)
                try:
                    result = await call_tool(name, checked)
                except Exception as error:  # noqa: BLE001 - ошибка инструмента уходит модели текстом
                    sources.append(sources_entry(name, False, error=True))
                    log.warning("orchestrator_tool_error", tool=name, error=str(error)[:200])
                    messages.append(
                        _tool_message(call_id, name, {"error": f"Инструмент вернул ошибку: {error}"})
                    )
                    continue
                sources.append(sources_entry(name, result.cached))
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
            request_id=request_id,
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
            request_id=request_id,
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
            request_id=request_id,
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
            request_id=request_id,
            reason="numbers",
            invented_numbers=invented,
        )

    return NarrativeResult(
        text=text,
        degraded=False,
        sources=sources,
        ttft_ms=ttft_ms,
        elapsed_ms=(time.monotonic() - started) * 1000,
        model_calls=model_calls,
        request_id=request_id,
    )
