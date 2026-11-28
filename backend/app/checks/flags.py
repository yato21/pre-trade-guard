# START_MODULE_CONTRACT
#   PURPOSE: Собрать пять флагов ответа по порогам спеки: проскальзывание, концентрация, ГО, затраты, право на сделку.
#   SCOPE: Severity по порогам Thresholds, числа с единицами, статический текст, источники и estimated.
#           Сами расчёты цифр — в M-WALK-THE-BOOK, M-IS-DECOMPOSITION и M-ACCOUNT-SNAPSHOT.
#   DEPENDS: M-WALK-THE-BOOK, M-IS-DECOMPOSITION, M-ACCOUNT-SNAPSHOT
#   LINKS: M-PRETRADE-CHECKS, V-M-PRETRADE-CHECKS
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   FlagData - флаг с числами, текстом и источниками
#   slippage_flag - флаг проскальзывания
#   concentration_flag - флаг концентрации по бумаге и сектору
#   margin_flag - флаг достаточности ГО, включая случай без плеча
#   costs_flag - флаг издержек и ближайших событий
#   eligibility_flag - флаг торгового статуса и доступности типа заявки
#   build_flags - пять флагов в порядке спеки
#   FLAG_ORDER - порядок флагов в ответе
#   Severity - допустимые степени флага ok, info, warning
#   NORMAL_STATUSES - торговые статусы нормальных торгов
#   percent_word - форма слова «процент» для значения
#   ORDER_TYPE_NAMES - русские названия типов заявок для текста
#   BPS - множитель базисных пунктов
# END_MODULE_MAP
"""Пять флагов.

Флаги ничего не блокируют: severity — это ok, info или warning. Тексты шаблонные и описательные,
без оценок и советов. Пороги приходят из Thresholds, поэтому в этом модуле нет числовых литералов порогов.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Mapping, Sequence

from app.checks.thresholds import Thresholds

Severity = Literal["ok", "info", "warning"]
FLAG_ORDER: tuple[str, ...] = ("slippage", "concentration", "margin", "costs", "eligibility")

# Нормальные торги приходят двумя статусами: основной и дилерский. Песочница отдаёт дилерский
# даже для ликвидных бумаг, поэтому одного значения недостаточно (проверено живым вызовом).
NORMAL_STATUSES = frozenset({
    "SECURITY_TRADING_STATUS_NORMAL_TRADING",
    "SECURITY_TRADING_STATUS_DEALER_NORMAL_TRADING",
})
ORDER_TYPE_NAMES = {"limit": "лимитная", "market": "рыночная", "bestprice": "по лучшей цене"}
BPS = Decimal(10000)


@dataclass(frozen=True)
class FlagData:
    id: str
    severity: Severity
    values: dict[str, float]
    message: str
    sources: tuple[Mapping[str, Any], ...]
    estimated: bool


def _higher_is_worse(value: Decimal, info: Decimal, warning: Decimal) -> Severity:
    if value >= warning:
        return "warning"
    if value >= info:
        return "info"
    return "ok"


# START_CONTRACT: percent_word
#   PURPOSE: Согласовать слово «процент» с числом: 1 процент, 2 процента, 25 процентов.
#   INPUTS: { value: Decimal - значение в процентах }
#   OUTPUTS: { str - форма слова }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: percent_word
def percent_word(value: Decimal) -> str:
    """Форма слова «процент» для значения: дробные всегда «процента»."""
    if value != value.to_integral_value():
        return "процента"
    last_two = int(value) % 100
    if 11 <= last_two <= 14:
        return "процентов"
    last = last_two % 10
    if last == 1:
        return "процент"
    if 2 <= last <= 4:
        return "процента"
    return "процентов"


def _fmt(value: Decimal) -> str:
    return f"{value:.2f}"


# START_CONTRACT: slippage_flag
#   PURPOSE: Оценить проскальзывание по порогам info и warning.
#   INPUTS: { slippage_bps: Decimal - проскальзывание в б.п., sources: Sequence[Mapping] - источники,
#             thresholds: Thresholds - пороги, estimated: bool - признак оценки }
#   OUTPUTS: { FlagData - флаг slippage }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: slippage_flag
def slippage_flag(
    slippage_bps: Decimal,
    sources: Sequence[Mapping[str, Any]],
    thresholds: Thresholds,
    estimated: bool = False,
) -> FlagData:
    severity = _higher_is_worse(slippage_bps, thresholds.slippage_info, thresholds.slippage_warning)
    if severity == "warning":
        message = f"Проскальзывание {_fmt(slippage_bps)} б.п. не ниже предупредительного порога {_fmt(thresholds.slippage_warning)}."
    elif severity == "info":
        message = f"Проскальзывание {_fmt(slippage_bps)} б.п. в диапазоне внимания от {_fmt(thresholds.slippage_info)}."
    else:
        message = f"Проскальзывание {_fmt(slippage_bps)} б.п. ниже порога внимания {_fmt(thresholds.slippage_info)}."
    return FlagData(
        id="slippage",
        severity=severity,
        values={"slippageBps": float(slippage_bps)},
        message=message,
        sources=tuple(sources),
        estimated=estimated,
    )


# START_CONTRACT: concentration_flag
#   PURPOSE: Оценить долю бумаги и долю сектора после сделки.
#   INPUTS: { share_after: Decimal | None - доля бумаги в процентах, sector_after: Decimal | None - доля сектора,
#             sources, thresholds, estimated }
#   OUTPUTS: { FlagData - флаг concentration }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: concentration_flag
def concentration_flag(
    share_after: Decimal | None,
    sector_after: Decimal | None,
    sources: Sequence[Mapping[str, Any]],
    thresholds: Thresholds,
    estimated: bool = False,
) -> FlagData:
    values: dict[str, float] = {}
    if share_after is not None:
        values["shareAfter"] = float(share_after)
    if sector_after is not None:
        values["sectorAfter"] = float(sector_after)

    if share_after is None and sector_after is None:
        return FlagData(
            id="concentration",
            severity="warning",
            values={"shareAfter": 0.0},
            message="Доля бумаги и сектора не рассчитана: нет портфеля или сектора инструмента.",
            sources=tuple(sources),
            estimated=True,
        )

    share_severity: Severity = "ok"
    if share_after is not None:
        share_severity = _higher_is_worse(share_after, thresholds.share_info, thresholds.share_warning)
    sector_severity: Severity = "ok"
    if sector_after is not None:
        sector_severity = _higher_is_worse(sector_after, thresholds.sector_info, thresholds.sector_warning)

    rank = {"ok": 0, "info": 1, "warning": 2}
    severity = max((share_severity, sector_severity), key=lambda item: rank[item])

    parts = []
    if share_after is not None:
        if share_after > 100:
            # Доля считается от ликвидной части портфеля: у заявки больше портфеля процент
            # перестаёт читаться, поэтому называем, во сколько раз заявка больше.
            multiple = share_after / Decimal(100)
            parts.append(
                f"заявка больше ликвидной части портфеля в {_fmt(multiple)} раза, "
                f"поэтому доля бумаги превысит 100 процентов (порог {_fmt(thresholds.share_warning)})"
            )
        else:
            parts.append(
                f"доля бумаги после сделки {_fmt(share_after)} {percent_word(share_after)} от ликвидной "
                f"части портфеля при пороге {_fmt(thresholds.share_warning)} "
                f"{percent_word(thresholds.share_warning)}"
            )
    if sector_after is not None:
        parts.append(
            f"доля сектора {_fmt(sector_after)} {percent_word(sector_after)} при пороге "
            f"{_fmt(thresholds.sector_warning)} {percent_word(thresholds.sector_warning)}"
        )
    message = "Концентрация: " + "; ".join(parts) + "."

    return FlagData(
        id="concentration",
        severity=severity,
        values=values,
        message=message,
        sources=tuple(sources),
        estimated=estimated,
    )


# START_CONTRACT: margin_flag
#   PURPOSE: Оценить достаточность маржи после сделки; без плеча сообщить, что ГО не требуется.
#   INPUTS: { sufficiency: Decimal | None - уровень достаточности после сделки,
#             margin_rub: Decimal | None - маржа новой позиции, sources, thresholds, estimated }
#   OUTPUTS: { FlagData - флаг margin }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: margin_flag
def margin_flag(
    sufficiency: Decimal | None,
    margin_rub: Decimal | None,
    sources: Sequence[Mapping[str, Any]],
    thresholds: Thresholds,
    estimated: bool = False,
    reason: str | None = None,
) -> FlagData:
    if sufficiency is None:
        if reason == "no_rate":
            return FlagData(
                id="margin",
                severity="info",
                values={"noRate": 1.0},
                message="ГО не рассчитано: риск-ставка по инструменту недоступна.",
                sources=tuple(sources),
                estimated=True,
            )
        values = {"marginRub": float(margin_rub)} if margin_rub is not None else {"noMargin": 1.0}
        return FlagData(
            id="margin",
            severity="ok",
            values=values,
            message="ГО не требуется: startingMargin равен нулю, уровень достаточности не рассчитывается.",
            sources=tuple(sources),
            estimated=estimated,
        )

    if sufficiency < thresholds.margin_warning:
        severity: Severity = "warning"
        message = (
            f"Уровень достаточности после сделки {_fmt(sufficiency)} ниже порога "
            f"{_fmt(thresholds.margin_warning)}."
        )
    elif sufficiency <= thresholds.margin_info:
        severity = "info"
        message = (
            f"Уровень достаточности после сделки {_fmt(sufficiency)} в диапазоне "
            f"{_fmt(thresholds.margin_warning)}–{_fmt(thresholds.margin_info)}."
        )
    else:
        severity = "ok"
        message = (
            f"Уровень достаточности после сделки {_fmt(sufficiency)} выше "
            f"{_fmt(thresholds.margin_info)}."
        )

    values = {"sufficiency": float(sufficiency)}
    if margin_rub is not None:
        values["marginRub"] = float(margin_rub)
    return FlagData(
        id="margin",
        severity=severity,
        values=values,
        message=message,
        sources=tuple(sources),
        estimated=estimated,
    )


# START_CONTRACT: costs_flag
#   PURPOSE: Объединить комиссию, проскальзывание и ближайшее событие по бумаге.
#   INPUTS: { fees_bps: Decimal, slippage_bps: Decimal, event_days: int | None - дней до события,
#             sources, thresholds, estimated }
#   OUTPUTS: { FlagData - флаг costs }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: costs_flag
def costs_flag(
    fees_bps: Decimal,
    slippage_bps: Decimal,
    event_days: int | None,
    sources: Sequence[Mapping[str, Any]],
    thresholds: Thresholds,
    estimated: bool = False,
) -> FlagData:
    total = fees_bps + slippage_bps
    severity = _higher_is_worse(total, thresholds.costs_info, thresholds.costs_warning)
    if event_days is not None:
        severity = "warning"

    values = {
        "totalBps": float(total),
        "feesBps": float(fees_bps),
        "slippageBps": float(slippage_bps),
    }
    if event_days is not None:
        values["eventDays"] = float(event_days)

    base = f"Полные издержки {_fmt(total)} б.п. при комиссии {_fmt(fees_bps)} б.п."
    if event_days is not None:
        message = (
            f"{base}; событие по бумаге через {event_days} календарных дней в пределах "
            f"{thresholds.event_horizon_days}."
        )
    elif severity == "warning":
        message = f"{base} не ниже предупредительного порога {_fmt(thresholds.costs_warning)}."
    elif severity == "info":
        message = f"{base} в диапазоне внимания от {_fmt(thresholds.costs_info)}."
    else:
        message = f"{base} ниже порога внимания {_fmt(thresholds.costs_info)}."

    return FlagData(
        id="costs",
        severity=severity,
        values=values,
        message=message,
        sources=tuple(sources),
        estimated=estimated,
    )


# START_CONTRACT: eligibility_flag
#   PURPOSE: Оценить торговый статус, доступность типа заявки и доступность инструмента через API.
#   INPUTS: { status: str | None, order_type: str, limit_orders: bool | None, market_orders: bool | None,
#             bestprice_orders: bool | None, api_trade_available: bool, sources, thresholds }
#   OUTPUTS: { FlagData - флаг eligibility }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: eligibility_flag
def eligibility_flag(
    *,
    status: str | None,
    order_type: str,
    limit_orders: bool | None,
    market_orders: bool | None,
    bestprice_orders: bool | None,
    api_trade_available: bool,
    sources: Sequence[Mapping[str, Any]],
    thresholds: Thresholds,
    qualification_checked: bool = True,
) -> FlagData:
    available_by_type = {
        "limit": limit_orders,
        "market": market_orders,
        "bestprice": bestprice_orders,
    }
    order_available = available_by_type.get(order_type)
    # Неизвестность — не запрет: отказ инструмента не должен читаться как «торговать нельзя».
    status_unknown = status is None
    availability_unknown = order_available is None
    status_normal = status in NORMAL_STATUSES
    estimated = status_unknown or availability_unknown or not qualification_checked
    order_name = ORDER_TYPE_NAMES.get(order_type, order_type)

    values: dict[str, float] = {}
    if not status_unknown:
        values["statusNormal"] = 1.0 if status_normal else 0.0
    if not availability_unknown:
        values["orderTypeAvailable"] = 1.0 if order_available else 0.0
    values["apiTradingAvailable"] = 1.0 if api_trade_available else 0.0

    prohibitions: list[str] = []
    if not status_unknown and not status_normal:
        prohibitions.append("торговый статус не позволяет торговать")
    if not availability_unknown and not order_available:
        prohibitions.append(f"{order_name} заявка недоступна")
    if not api_trade_available:
        prohibitions.append("инструмент недоступен через API")

    if prohibitions:
        message = "Право на сделку: " + "; ".join(prohibitions) + "."
        severity: Severity = "warning"
    elif status_unknown or availability_unknown or not qualification_checked:
        unchecked = []
        if status_unknown or availability_unknown:
            unchecked.append("торговый статус не получен")
        if not qualification_checked:
            unchecked.append("квалификация не проверена")
        message = f"Право на сделку: {'; '.join(unchecked)}, {order_name} заявка не проверена."
        severity = "info"
    else:
        message = (
            f"Право на сделку: торговый статус нормальный, {order_name} заявка доступна."
        )
        severity = "ok"

    return FlagData(
        id="eligibility",
        severity=severity,
        values=values,
        message=message,
        sources=tuple(sources),
        estimated=estimated,
    )


# START_CONTRACT: build_flags
#   PURPOSE: Вернуть ровно пять флагов в порядке спеки.
#   INPUTS: { flags: Sequence[FlagData] - посчитанные флаги }
#   OUTPUTS: { list[FlagData] - флаги в порядке FLAG_ORDER }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: build_flags
def build_flags(flags: Sequence[FlagData]) -> list[FlagData]:
    by_id = {flag.id: flag for flag in flags}
    missing = [flag_id for flag_id in FLAG_ORDER if flag_id not in by_id]
    if missing:
        raise ValueError(f"Не хватает флагов: {missing}")
    extra = [flag.id for flag in flags if flag.id not in FLAG_ORDER]
    if extra:
        raise ValueError(f"Лишние флаги: {extra}")
    return [by_id[flag_id] for flag_id in FLAG_ORDER]
