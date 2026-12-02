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
#   FLAG_ORDER - порядок флагов в ответе (владелец — M-CHECK-API, здесь псевдоним FLAG_IDS)
#   NORMAL_STATUSES - торговые статусы нормальных торгов
#   percent_word - форма слова «процент» для значения
#   ORDER_TYPE_NAMES - русские названия типов заявок для текста
# END_MODULE_MAP
"""Пять флагов.

Флаги ничего не блокируют: severity — это ok, info или warning. Тексты шаблонные и описательные,
без оценок и советов. Пороги приходят из Thresholds, поэтому в этом модуле нет числовых литералов порогов.
Степень флага и порядок флагов объявлены контрактом (M-CHECK-API) и здесь только переиспользуются.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping, Sequence

from app.api.schemas import FLAG_IDS, Severity
from app.scalars import ZERO
from app.checks.thresholds import Thresholds

# Порядок флагов в ответе держит контракт: здесь тот же кортеж под привычным именем.
FLAG_ORDER: tuple[str, ...] = FLAG_IDS

# Нормальные торги приходят двумя статусами: основной и дилерский. Песочница отдаёт дилерский
# даже для ликвидных бумаг, поэтому одного значения недостаточно (проверено живым вызовом).
NORMAL_STATUSES = frozenset({
    "SECURITY_TRADING_STATUS_NORMAL_TRADING",
    "SECURITY_TRADING_STATUS_DEALER_NORMAL_TRADING",
})
ORDER_TYPE_NAMES = {"limit": "лимитная", "market": "рыночная", "bestprice": "по лучшей цене"}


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
    *,
    base_rub: Decimal | None = None,
    base_source: str = "broker",
) -> FlagData:
    values: dict[str, float] = {}
    if share_after is not None:
        values["shareAfter"] = float(share_after)
    if sector_after is not None:
        values["sectorAfter"] = float(sector_after)
    if base_rub is not None:
        values["baseRub"] = float(base_rub)
        # Источник базы: 1 — портфель брокера, 2 — сумма позиций, 3 — ликвидная часть.
        # Клиент и тесты видят, от чего считана доля: иначе доля «прыгает» между ответами (C-039).
        values["baseSourceCode"] = {"broker": 1.0, "assets": 2.0, "liquid": 3.0}.get(base_source, 0.0)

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
            # Знаменатель — портфель после сделки, поэтому заявка сама за 100% не выходит. Больше
            # 100% возможно, когда и без заявки позиция больше портфеля (плечо): тогда называем,
            # во сколько раз, — пятизначный процент не читается (C-039).
            multiple = share_after / Decimal(100)
            parts.append(
                f"позиция после сделки больше портфеля в {_fmt(multiple)} раза, "
                f"поэтому доля бумаги превысит 100 процентов (порог {_fmt(thresholds.share_warning)})"
            )
        else:
            parts.append(
                f"доля бумаги после сделки {_fmt(share_after)} {percent_word(share_after)} от стоимости "
                f"портфеля при пороге {_fmt(thresholds.share_warning)} "
                f"{percent_word(thresholds.share_warning)}"
            )
    if sector_after is not None:
        if sector_after > 100:
            # Сектор больше портфеля — та же история, что с бумагой: процент не читается.
            sector_multiple = sector_after / Decimal(100)
            parts.append(
                f"сектор больше портфеля в {_fmt(sector_multiple)} раза "
                f"(порог {_fmt(thresholds.sector_warning)})"
            )
        else:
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
    *,
    level_after: Decimal | None = None,
    distance_to_call_rub: Decimal | None = None,
    distance_to_call_share: Decimal | None = None,
    missing_funds: Decimal | None = None,
    threshold_set: bool = False,
) -> FlagData:
    """Флаг маржи: наша оценка покрытия и уровень в шкале брокера, не подменяя друг друга.

    `sufficiency` — наша оценка покрытия (пороги внимания и предупреждения относятся к ней).
    `level_after` — уровень достаточности в шкале брокера; по нему считается severity требования
    (порог 1 — новые позиции недоступны, 0 — требование о внесении средств). Расстояние до
    требования отдаётся только когда брокер задал минимальную маржу; при незаданном пороге
    в значениях признак `thresholdNotSet`, а не выдуманное число (C-031).
    """

    def extra_values(values: dict[str, float]) -> dict[str, float]:
        if distance_to_call_rub is not None:
            values["distanceToCallRub"] = float(distance_to_call_rub)
        if distance_to_call_share is not None:
            values["distanceToCallShare"] = float(distance_to_call_share)
        if missing_funds is not None and missing_funds > 0:
            values["missingFundsRub"] = float(missing_funds)
        if not threshold_set:
            values["thresholdNotSet"] = 1.0
        return values

    def threshold_note() -> str:
        if not threshold_set:
            return " Порог требования о внесении средств брокером не задан."
        if missing_funds is not None and missing_funds > 0:
            return f" Требуется внести {_fmt(missing_funds)} ₽."
        if distance_to_call_rub is not None:
            return f" До требования о внесении средств {_fmt(distance_to_call_rub)} ₽."
        return ""

    def call_severity() -> Severity:
        if level_after is None:
            return "ok"
        if level_after <= ZERO:
            return "warning"
        if level_after < Decimal(1):
            return "info"
        return "ok"

    if sufficiency is None:
        if reason == "no_rate":
            return FlagData(
                id="margin",
                severity="info",
                values=extra_values({"noRate": 1.0}),
                message=(
                    "ГО не рассчитано: риск-ставка по инструменту недоступна." + threshold_note()
                ),
                sources=tuple(sources),
                estimated=True,
            )
        values = extra_values(
            {"marginRub": float(margin_rub)} if margin_rub is not None else {"noMargin": 1.0}
        )
        return FlagData(
            id="margin",
            severity=call_severity(),
            values=values,
            message=(
                "Уровень достаточности не рассчитывается: начальная маржа счёта нулевая."
                if reason == "no_margin"
                else "ГО не требуется: startingMargin равен нулю, уровень достаточности не рассчитывается."
            )
            + threshold_note(),
            sources=tuple(sources),
            estimated=estimated,
        )

    if sufficiency < thresholds.margin_warning:
        severity: Severity = "warning"
        message = (
            f"Покрытие ГО после сделки {_fmt(sufficiency)} ниже порога "
            f"{_fmt(thresholds.margin_warning)}."
        )
    elif sufficiency <= thresholds.margin_info:
        severity = "info"
        message = (
            f"Покрытие ГО после сделки {_fmt(sufficiency)} в диапазоне "
            f"{_fmt(thresholds.margin_warning)}–{_fmt(thresholds.margin_info)}."
        )
    else:
        severity = "ok"
        message = (
            f"Покрытие ГО после сделки {_fmt(sufficiency)} выше "
            f"{_fmt(thresholds.margin_info)}."
        )

    call = call_severity()
    order = {"ok": 0, "info": 1, "warning": 2}
    if order[call] > order[severity]:
        severity = call
    message += threshold_note()

    values = {"sufficiency": float(sufficiency)}
    if margin_rub is not None:
        values["marginRub"] = float(margin_rub)
    extra_values(values)
    if level_after is not None:
        values["levelAfter"] = float(level_after)
        # Уровень приблизительный: стоимость портфеля заменена ликвидной частью, а прирост
        # минимальной маржи от заявки не учтён (минимальных ставок риска API не отдаёт).
        values["levelEstimated"] = 1.0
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
    # Severity отражает сами издержки. Близкое событие — отдельная новость (аномалия near_event
    # со своей важностью) и не вправе объявлять издержки высокими: это разные причины.
    severity = _higher_is_worse(total, thresholds.costs_info, thresholds.costs_warning)

    values = {
        "totalBps": float(total),
        "feesBps": float(fees_bps),
        "slippageBps": float(slippage_bps),
    }
    if event_days is not None:
        values["eventDays"] = float(event_days)

    base = f"Полные издержки {_fmt(total)} б.п. при комиссии {_fmt(fees_bps)} б.п."
    # Причину статуса называем всегда по издержкам, а событие добавляем отдельным предложением:
    # иначе предупреждение по издержкам читалось бы как следствие события.
    if severity == "warning":
        message = f"{base} не ниже предупредительного порога {_fmt(thresholds.costs_warning)}."
    elif severity == "info":
        message = f"{base} в диапазоне внимания от {_fmt(thresholds.costs_info)}."
    else:
        message = f"{base} ниже порога внимания {_fmt(thresholds.costs_info)}."
    if event_days is not None:
        message += (
            f" Событие по бумаге через {event_days} календарных дней в пределах "
            f"{thresholds.event_horizon_days}."
        )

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
#             bestprice_orders: bool | None, api_trade_available: bool, sources }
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
    estimated = status_unknown or availability_unknown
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
    elif status_unknown or availability_unknown:
        message = (
            f"Право на сделку: торговый статус не получен, {order_name} заявка не проверена."
        )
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
#   PURPOSE: Вернуть ровно пять флагов в порядке контракта: порядок сверяется с FLAG_ORDER,
#     который теперь тот же кортеж, что FLAG_IDS контракта ответа.
#   INPUTS: { flags: Sequence[FlagData] - посчитанные флаги }
#   OUTPUTS: { list[FlagData] - флаги в порядке FLAG_ORDER }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: build_flags
def build_flags(flags: Sequence[FlagData]) -> list[FlagData]:
    """Порядок — здешняя ответственность; уникальность набора проверяет контракт ответа."""
    by_id = {flag.id: flag for flag in flags}
    missing = [flag_id for flag_id in FLAG_ORDER if flag_id not in by_id]
    if missing:
        raise ValueError(f"Не хватает флагов: {missing}")
    extra = [flag.id for flag in flags if flag.id not in FLAG_ORDER]
    if extra:
        raise ValueError(f"Лишние флаги: {extra}")
    return [by_id[flag_id] for flag_id in FLAG_ORDER]
