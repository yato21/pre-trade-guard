# START_MODULE_CONTRACT
#   PURPOSE: Замер калибровки вероятности исполнения на минутных свечах: сравнить предсказанные
#     вероятности с фактом, измерить вклад известных ошибок и записать метрики в артефакт.
#   SCOPE: Построение окон по закрытым свечам, варианты расчёта, метрики, CLI и артефакт.
#     Продуктовый расчёт и контракт /check не меняются.
#   DEPENDS: M-MCP-CLIENT, M-MARKET-SNAPSHOT
#   LINKS: M-EXECUTION-ALTERNATIVES, V-M-CHECK-UI
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   BINS - границы корзин надёжности
#   MIN_INSTRUMENT_COVERAGE - минимальное покрытие бумаги для вывода по когорте
#   GAP_SHORT_MINUTES - порог, до которого разрыв считается потерей данных
#   apply_coverage_rule - правило «бедная данными бумага отменяет вывод по когорте»
#   BOOTSTRAP_BLOCK_WINDOWS - размер блока бутстрэпа по времени
#   BOOTSTRAP_ITERATIONS - число итераций бутстрэпа
#   BOOTSTRAP_SEED - зерно детерминированного бутстрэпа
#   CANDLE_CHUNK_DAYS - размер окна запроса свечей
#   MCP_RETRY_ATTEMPTS - число попыток вызова инструмента MCP
#   MCP_RETRY_BACKOFF_SECONDS - база паузы между попытками
#   call_with_retries - вызов инструмента MCP с повторами
#   CandlePoint - минутная свеча с Decimal-ценами
#   DeterministicRandom - воспроизводимый ГПСЧ для бутстрэпа
#   HOLDOUT_SHARE - доля отложенной части по времени
#   MIN_OBSERVATIONS - минимум наблюдений для решения
#   Observation - наблюдение: предсказание и факт по тику и варианту
#   RANGE_MIN_OBSERVATIONS - минимум наблюдений в корзине для проверки надёжности
#   RANGE_TOLERANCE - допустимое расхождение в рабочем диапазоне вероятностей
#   SECONDS_IN_MINUTE - секунд в минуте
#   SLOPE_MAX - верхняя граница наклона
#   SLOPE_MIN - нижняя граница наклона
#   TICK_GRID - сетка расстояний в тиках
#   VARIANTS - варианты расчёта: fixed, absolute, open_candle
#   Window - окно наблюдения из смежных закрытых свечей
#   bootstrap_skill - детерминированный блочный бутстрэп интервала skill
#   build_windows - окна только из смежных закрытых свечей
#   decide - правило решения по метрикам
#   evaluate - Brier, skill, наклон и бины
#   load_candles - загрузка минутных свечей за период
#   load_tick_size - шаг цены бумаги
#   main - CLI
#   measure_instrument - все наблюдения по одной бумаге
#   run - замер по когортам и запись артефакта
#   summarize - метрики калибровки по одному горизонту
#   window_reach - достигнут ли уровень внутри окна
# END_MODULE_MAP
"""Замер калибровки вероятности исполнения (C-007).

Модуль — измерительный инструмент, а не продуктовый расчёт. Он строит окна только по закрытым
минутным свечам, исключает свечу решения, считает предсказанные вероятности и фактические исходы
и отдаёт по каждому варианту метрики калибровки. Правило решения зафиксировано константами ниже
и не подбирается по результату.
"""

from __future__ import annotations

import argparse
import asyncio
import bisect
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT, Settings
from app.execution.alternatives import MAX_GRID_K
from app.market.snapshot import Candle, parse_candles, parse_quotation
from app.mcp.client import MCPClient, MCPError

# ── Константы правила решения: фиксируются до прогона, не подбираются по результату ──

HOLDOUT_SHARE = 0.3
MIN_OBSERVATIONS = 500
BOOTSTRAP_BLOCK_WINDOWS = 30
BOOTSTRAP_ITERATIONS = 1000
BOOTSTRAP_SEED = 20261126
RANGE_MIN_OBSERVATIONS = 20
RANGE_TOLERANCE = 0.10
SLOPE_MIN = 0.8
SLOPE_MAX = 1.2
BINS: tuple[tuple[float, float], ...] = (
    (0.0, 0.2),
    (0.2, 0.4),
    (0.4, 0.6),
    (0.6, 0.8),
    (0.8, 1.01),
)
VARIANTS = ("fixed", "absolute", "open_candle")
TICK_GRID = tuple(range(MAX_GRID_K + 1))
CANDLE_CHUNK_DAYS = 1
SECONDS_IN_MINUTE = 60
MCP_RETRY_ATTEMPTS = 4
MCP_RETRY_BACKOFF_SECONDS = 1.0
MIN_INSTRUMENT_COVERAGE = 0.10
GAP_SHORT_MINUTES = 10


# ── Типы ──────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CandlePoint:
    """Минутная свеча с Decimal-ценами."""

    at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal

    @classmethod
    def from_candle(cls, candle: Candle) -> "CandlePoint":
        return cls(at=candle.at, open=candle.open, high=candle.high, low=candle.low, close=candle.close)


@dataclass(frozen=True)
class Window:
    """Окно наблюдения, состоящее только из закрытых смежных свечей."""

    decision_index: int
    at: datetime
    reference_price: Decimal
    lowest: Decimal
    highest: Decimal


@dataclass(frozen=True)
class Observation:
    """Наблюдение калибровки: предсказание и факт по конкретному тику и горизонту."""

    horizon_minutes: int
    ticks: int
    predicted: float
    realized: int
    at: datetime
    variant: str = "fixed"


# ── Детерминированный ГПСЧ для бутстрэпа ──────────────────────────────────────────────


class DeterministicRandom:
    """Линейный конгруэнтный генератор: бутстрэп воспроизводим без системного источника случайности."""

    def __init__(self, seed: int) -> None:
        self._state = seed & 0xFFFFFFFF

    def next_int(self, upper: int) -> int:
        self._state = (1103515245 * self._state + 12345) & 0x7FFFFFFF
        return self._state % upper if upper > 0 else 0


# ── Загрузка данных ───────────────────────────────────────────────────────────────────


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# START_CONTRACT: call_with_retries
#   PURPOSE: Вызвать инструмент MCP с ограниченными повторами: замер делает около тысячи запросов,
#     и один сетевой сбой не должен обнулять прогон.
#   INPUTS: { client: MCPClient - клиент, tool: str - имя инструмента, arguments: Mapping - аргументы,
#             attempts: int - число попыток, backoff: float - база паузы в секундах }
#   OUTPUTS: { Any - ответ инструмента }
#   SIDE_EFFECTS: [HTTP-вызовы к MCP, паузы между попытками]
# END_CONTRACT: call_with_retries
async def call_with_retries(
    client: MCPClient,
    tool: str,
    arguments: Mapping[str, Any],
    attempts: int | None = None,
    backoff: float | None = None,
):
    # Значения читаются в момент вызова: константы остаются настраиваемыми и проверяемыми.
    attempts = MCP_RETRY_ATTEMPTS if attempts is None else attempts
    backoff = MCP_RETRY_BACKOFF_SECONDS if backoff is None else backoff
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            return await client.call_tool(tool, dict(arguments))
        except MCPError as error:
            last_error = error
            if attempt < attempts - 1 and backoff > 0:
                await asyncio.sleep(backoff * (2**attempt))
    raise last_error if last_error else RuntimeError(f"{tool}: нет ответа")


# START_CONTRACT: load_candles
#   PURPOSE: Загрузить минутные свечи за период, разбив запрос по суткам; неудачные сутки считаются
#     пропущенными, а не обнуляют замер.
#   INPUTS: { client: MCPClient - клиент MCP, instrument_id: str - бумага,
#             start: datetime - начало периода, end: datetime - конец периода }
#   OUTPUTS: { tuple[list[CandlePoint], int] - свечи по возрастанию времени и число неудачных суток }
#   SIDE_EFFECTS: [HTTP-вызовы к MCP]
# END_CONTRACT: load_candles
async def load_candles(
    client: MCPClient, instrument_id: str, start: datetime, end: datetime
) -> tuple[list[CandlePoint], int]:
    points: dict[datetime, CandlePoint] = {}
    failed = 0
    cursor = start
    while cursor < end:
        chunk_end = min(cursor + timedelta(days=CANDLE_CHUNK_DAYS), end)
        try:
            result = await call_with_retries(
                client,
                "invest_get_candles",
                {
                    "instrumentId": instrument_id,
                    "interval": "CANDLE_INTERVAL_1_MIN",
                    "from": _iso(cursor),
                    "to": _iso(chunk_end),
                },
            )
        except MCPError:
            failed += 1
            cursor = chunk_end
            continue
        payload = result.data or {}
        if payload.get("candles"):
            for candle in parse_candles(payload):
                points[candle.at] = CandlePoint.from_candle(candle)
        cursor = chunk_end
    return [points[at] for at in sorted(points)], failed


# START_CONTRACT: load_tick_size
#   PURPOSE: Определить минимальный шаг цены бумаги: у акции через invest_get_share, у облигации
#     через invest_get_bond.
#   INPUTS: { client: MCPClient - клиент MCP, instrument_id: str - бумага }
#   OUTPUTS: { Decimal - шаг цены }
#   SIDE_EFFECTS: [HTTP-вызовы к MCP]
# END_CONTRACT: load_tick_size
async def load_tick_size(client: MCPClient, instrument_id: str) -> Decimal:
    for tool in ("invest_get_share", "invest_get_bond"):
        try:
            result = await call_with_retries(
                client,
                tool,
                {
                    "instrumentId": instrument_id,
                    "idType": "INSTRUMENT_ID_TYPE_TICKER",
                    # MinPriceIncrement приходит только в MARKET_DATA: без неё шкалы не видно.
                    "responseView": ["MARKET_DATA"],
                },
            )
        except Exception:  # noqa: BLE001 - бумага может отсутствовать в одном из инструментов
            continue
        instrument = (result.data or {}).get("instrument") or {}
        raw = instrument.get("minPriceIncrement")
        if raw:
            tick = parse_quotation(raw)
            if tick and tick > 0:
                return tick
    raise ValueError(f"не удалось определить шаг цены для {instrument_id}")


# ── Окна ──────────────────────────────────────────────────────────────────────────────


# START_CONTRACT: build_windows
#   PURPOSE: Разбить ряд на неперекрывающиеся окна только из смежных минутных свечей; свеча решения
#     в окно не входит.
#   INPUTS: { candles: Sequence[CandlePoint] - минутный ряд, horizon: int - длина окна в минутах }
#   OUTPUTS: { tuple[list[Window], int] - валидные окна и число позиций, пропущенных из-за разрывов }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: build_windows
def build_windows(candles: Sequence[CandlePoint], horizon: int) -> tuple[list[Window], dict[str, int]]:
    ordered = sorted(candles, key=lambda item: item.at)
    gaps = {"short": 0, "long": 0}
    if len(ordered) < horizon + 1:
        return [], gaps
    by_time = {candle.at: candle for candle in ordered}
    step = timedelta(minutes=1)
    windows: list[Window] = []
    index = 0
    while index + horizon < len(ordered):
        decision = ordered[index]
        times = [ordered[index + offset].at for offset in range(horizon + 1)]
        contiguous = all(times[position + 1] - times[position] == step for position in range(horizon))
        if not contiguous:
            # Короткий разрыв похож на потерю данных, длинный — на перерыв между сессиями.
            length = (times[-1] - times[0]).total_seconds() / SECONDS_IN_MINUTE
            gaps["short" if length <= GAP_SHORT_MINUTES else "long"] += 1
            index += 1
            continue
        window_candles = [by_time[at] for at in times[1:]]
        windows.append(
            Window(
                decision_index=index,
                at=decision.at,
                reference_price=decision.close,
                lowest=min(candle.low for candle in window_candles),
                highest=max(candle.high for candle in window_candles),
            )
        )
        index += horizon
    return windows, gaps


def _leaked_window(candles: Sequence[CandlePoint], window: Window, horizon: int) -> Window:
    """Окно, включающее свечу решения: воспроизведение ошибки «незакрытая свеча».

    Свечу решения ищем по времени, а не по индексу: индекс имеет смысл только внутри отсортированного
    ряда, и опираться на него в помощнике — латентная ошибка для любого другого входа.
    """
    ordered = sorted(candles, key=lambda item: item.at)
    positions = {candle.at: index for index, candle in enumerate(ordered)}
    start = positions.get(window.at)
    if start is None:
        return window
    window_candles = ordered[start : start + horizon]
    if len(window_candles) < horizon:
        return window
    return Window(
        decision_index=start,
        at=window.at,
        reference_price=window.reference_price,
        lowest=min(candle.low for candle in window_candles),
        highest=max(candle.high for candle in window_candles),
    )


# START_CONTRACT: window_reach
#   PURPOSE: Определить, торговался ли рынок по цене не хуже лимитной внутри окна.
#   INPUTS: { window: Window - окно, side: str - buy или sell, ticks: int - расстояние в тиках,
#             tick_size: Decimal - шаг цены }
#   OUTPUTS: { int - 1 если цена достигнута, иначе 0 }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: window_reach
def window_reach(window: Window, side: str, ticks: int, tick_size: Decimal) -> int:
    distance = Decimal(ticks) * tick_size
    if side == "buy":
        return 1 if window.reference_price - window.lowest >= distance else 0
    return 1 if window.highest - window.reference_price >= distance else 0


# ── Наблюдения ───────────────────────────────────────────────────────────────────────


# START_CONTRACT: measure_instrument
#   PURPOSE: Собрать наблюдения по одной бумаге: доля прошлых окон с достижимой ценой и факт
#     текущего окна, включая варианты с абсолютной ценой и с незакрытой свечой.
#   INPUTS: { candles: Sequence[CandlePoint] - минутный ряд, tick_size: Decimal - шаг цены,
#             horizons: Sequence[int] - горизонты, side: str - сторона заявки }
#   OUTPUTS: { dict - наблюдения по горизонтам и покрытие данными }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: measure_instrument
def measure_instrument(
    candles: Sequence[CandlePoint],
    tick_size: Decimal,
    horizons: Sequence[int],
    side: str = "buy",
    variants: Sequence[str] = VARIANTS,
) -> dict[str, Any]:
    result: dict[str, Any] = {"coverage": {}, "records": {}}
    ordered = sorted(candles, key=lambda item: item.at)
    span_minutes = (
        int((ordered[-1].at - ordered[0].at).total_seconds() // SECONDS_IN_MINUTE) if ordered else 0
    )
    for horizon in horizons:
        windows, gaps = build_windows(ordered, horizon)
        possible = span_minutes // horizon if horizon else 0
        result["coverage"][str(horizon)] = {
            "windows": len(windows),
            "possible": possible,
            "gaps_short": gaps["short"],
            "gaps_long": gaps["long"],
            "share": round(len(windows) / possible, 4) if possible else 0.0,
        }

        history_hits = [0] * len(TICK_GRID)
        history_lows: list[Decimal] = []
        history_highs: list[Decimal] = []
        records: list[dict[str, Any]] = []

        for index, window in enumerate(windows):
            if index > 0:
                predicted_fixed = {
                    ticks: history_hits[ticks] / index for ticks in TICK_GRID
                }
                predicted_absolute = {} if "absolute" not in variants else {
                    ticks: _share_beyond(
                        history_lows if side == "buy" else history_highs,
                        window.reference_price,
                        ticks,
                        tick_size,
                        side,
                    )
                    / index
                    for ticks in TICK_GRID
                }
                leaked = _leaked_window(ordered, window, horizon)
                outcomes = {}
                if "open_candle" in variants:
                    outcomes["realized_open_candle"] = {
                        ticks: window_reach(leaked, side, ticks, tick_size) for ticks in TICK_GRID
                    }
                records.append(
                    {
                        "at": window.at.isoformat(),
                        "ticks": TICK_GRID,
                        "predicted_fixed": predicted_fixed,
                        "predicted_absolute": predicted_absolute,
                        "realized_fixed": {
                            ticks: window_reach(window, side, ticks, tick_size) for ticks in TICK_GRID
                        },
                        **outcomes,
                    }
                )

            for ticks in TICK_GRID:
                history_hits[ticks] += window_reach(window, side, ticks, tick_size)
            bisect.insort(history_lows, window.lowest)
            bisect.insort(history_highs, window.highest)

        result["records"][str(horizon)] = records
    return result


def _share_beyond(
    sorted_values: Sequence[Decimal],
    reference: Decimal,
    ticks: int,
    tick_size: Decimal,
    side: str,
) -> int:
    """Сколько исторических экстремумов оказались не хуже уровня, отсчитанного от текущей цены."""
    distance = Decimal(ticks) * tick_size
    if side == "buy":
        return bisect.bisect_right(sorted_values, reference - distance)
    return len(sorted_values) - bisect.bisect_left(sorted_values, reference + distance)


# ── Метрики ──────────────────────────────────────────────────────────────────────────


# START_CONTRACT: evaluate
#   PURPOSE: Посчитать Brier, skill, наклон, сдвиг и надёжность по наблюдениям отложенной части.
#   INPUTS: { observations: Sequence[Observation] - наблюдения отложенной части,
#             base_rates: Mapping[int, float] - историческая частота по каждому тику }
#   OUTPUTS: { tuple - brier, base_brier, skill, slope, intercept, бины }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: evaluate
def evaluate(
    observations: Sequence[Observation], base_rates: Mapping[int, float]
) -> tuple[float, float, float, float, float, list[dict[str, float]]]:
    if not observations:
        return 0.0, 0.0, 0.0, 0.0, 0.0, []
    brier = sum((item.predicted - item.realized) ** 2 for item in observations) / len(observations)
    base_brier = (
        sum(((base_rates.get(item.ticks, 0.0)) - item.realized) ** 2 for item in observations)
        / len(observations)
    )
    skill = 1 - brier / base_brier if base_brier > 0 else 0.0
    slope, intercept = _calibration_line(observations)
    return brier, base_brier, skill, slope, intercept, _reliability(observations)


def _window_errors(
    rows: Sequence[Mapping[str, Any]],
    predicted_key: str,
    realized_key: str,
    base_rates: Mapping[int, float],
) -> tuple[list[float], list[float]]:
    """Суммы квадратичных ошибок по каждому окну: блок бутстрэпа — окно, а не отдельный тик."""
    model: list[float] = []
    base: list[float] = []
    for row in rows:
        model_sum = 0.0
        base_sum = 0.0
        for ticks in TICK_GRID:
            predicted = float(row[predicted_key][ticks])
            realized = int(row[realized_key][ticks])
            base_rate = base_rates.get(ticks, 0.0)
            model_sum += (predicted - realized) ** 2
            base_sum += (base_rate - realized) ** 2
        model.append(model_sum)
        base.append(base_sum)
    return model, base


def _calibration_line(observations: Sequence[Observation]) -> tuple[float, float]:
    """Наклон и сдвиг прямой «факт от предсказания»: 0,8–1,2 означает честную уверенность."""
    count = len(observations)
    if count < 2:
        return 0.0, 0.0
    mean_p = sum(item.predicted for item in observations) / count
    mean_y = sum(item.realized for item in observations) / count
    variance = sum((item.predicted - mean_p) ** 2 for item in observations)
    if variance == 0:
        return 0.0, mean_y
    covariance = sum((item.predicted - mean_p) * (item.realized - mean_y) for item in observations)
    slope = covariance / variance
    return slope, mean_y - slope * mean_p


def _reliability(observations: Sequence[Observation]) -> list[dict[str, float]]:
    rows: list[dict[str, float]] = []
    for low, high in BINS:
        bucket = [item for item in observations if low <= item.predicted < high]
        if not bucket:
            continue
        rows.append(
            {
                "low": low,
                "high": high,
                "count": float(len(bucket)),
                "predicted": sum(item.predicted for item in bucket) / len(bucket),
                "realized": sum(item.realized for item in bucket) / len(bucket),
            }
        )
    return rows


# START_CONTRACT: bootstrap_skill
#   PURPOSE: Доверительный интервал Brier skill блочным бутстрэпом по времени. На вход идут суммы
#     квадратичных ошибок по окну: замер отдаёт сотни тысяч наблюдений, и попредметный пересбор
#     на каждой итерации был бы недопустимо дорогим.
#   INPUTS: { model_errors: Sequence[float] - суммы ошибок модели по окнам,
#             base_errors: Sequence[float] - суммы ошибок базовой частоты по окнам,
#             iterations: int - число итераций, block: int - размер блока в окнах }
#   OUTPUTS: { tuple[float, float] - нижняя и верхняя границы }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: bootstrap_skill
def bootstrap_skill(
    model_errors: Sequence[float],
    base_errors: Sequence[float],
    iterations: int = BOOTSTRAP_ITERATIONS,
    block: int = BOOTSTRAP_BLOCK_WINDOWS,
) -> tuple[float, float]:
    count = len(model_errors)
    if count < 2 or len(base_errors) != count:
        return 0.0, 0.0
    # Префиксные суммы делают выборку блока операцией O(1) вместо O(block).
    model_prefix = [0.0]
    base_prefix = [0.0]
    for index in range(count):
        model_prefix.append(model_prefix[-1] + model_errors[index])
        base_prefix.append(base_prefix[-1] + base_errors[index])

    rng = DeterministicRandom(BOOTSTRAP_SEED)
    blocks_total = max(1, count // block)
    skills: list[float] = []
    for _ in range(iterations):
        model_total = 0.0
        base_total = 0.0
        sampled = 0
        for _ in range(blocks_total):
            start = rng.next_int(max(1, count - block + 1))
            end = min(count, start + block)
            model_total += model_prefix[end] - model_prefix[start]
            base_total += base_prefix[end] - base_prefix[start]
            sampled += end - start
        if sampled and base_total > 0:
            skills.append(1 - model_total / base_total)
    if not skills:
        return 0.0, 0.0
    skills.sort()
    return skills[int(len(skills) * 0.05)], skills[min(len(skills) - 1, int(len(skills) * 0.95))]


# START_CONTRACT: decide
#   PURPOSE: Применить правило решения из спеки к метрикам когорты и горизонта.
#   INPUTS: { skill_low: float - нижняя граница skill, slope: float - наклон,
#             observations: int - число наблюдений, reliability: Sequence[Mapping] - бины }
#   OUTPUTS: { tuple[str, list[str]] - решение и причины }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: decide
def decide(
    skill_low: float,
    slope: float,
    observations: int,
    reliability: Sequence[Mapping[str, float]],
) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if observations < MIN_OBSERVATIONS:
        reasons.append(f"наблюдений {observations} меньше минимума {MIN_OBSERVATIONS}")
    if skill_low <= 0:
        reasons.append("нижняя граница Brier skill не больше нуля")
    if not SLOPE_MIN <= slope <= SLOPE_MAX:
        reasons.append(f"наклон {slope:.3f} вне {SLOPE_MIN}–{SLOPE_MAX}")
    for row in reliability:
        if row["low"] < 0.2 or row["high"] > 0.8:
            continue
        if row["count"] < RANGE_MIN_OBSERVATIONS:
            continue
        if abs(row["predicted"] - row["realized"]) > RANGE_TOLERANCE:
            reasons.append(
                f"в бине {row['low']:.1f}–{row['high']:.1f} расхождение "
                f"{abs(row['predicted'] - row['realized']):.2f} больше {RANGE_TOLERANCE}"
            )
    return ("candidate" if not reasons else "hidden"), reasons


# ── Сводка ───────────────────────────────────────────────────────────────────────────


# START_CONTRACT: summarize
#   PURPOSE: Посчитать метрики по каждому варианту: базовую частоту берём на первых 70% времени,
#     оценку — на последних 30%.
#   INPUTS: { records: Sequence[Mapping] - наблюдения горизонта, horizon: int - горизонт }
#   OUTPUTS: { dict - метрики и решение по вариантам }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: summarize
def summarize(
    records: Sequence[Mapping[str, Any]], horizon: int, variants: Sequence[str] = VARIANTS
) -> dict[str, Any]:
    if not records:
        return {"observations": 0, "holdout": 0, "variants": {}}
    ordered = sorted(records, key=lambda row: str(row["at"]))
    fit_end = max(1, int(len(ordered) * (1 - HOLDOUT_SHARE)))
    fit, holdout = ordered[:fit_end], ordered[fit_end:]

    results: dict[str, Any] = {}
    for variant in variants:
        predicted_key = "predicted_absolute" if variant == "absolute" else "predicted_fixed"
        realized_key = "realized_open_candle" if variant == "open_candle" else "realized_fixed"
        base_rates = _base_rates(fit, realized_key)
        observations = [
            Observation(
                horizon_minutes=horizon,
                ticks=ticks,
                predicted=float(row[predicted_key][ticks]),
                realized=int(row[realized_key][ticks]),
                at=datetime.fromisoformat(str(row["at"])),
                variant=variant,
            )
            for row in holdout
            for ticks in TICK_GRID
        ]
        brier, base_brier, skill, slope, intercept, reliability = evaluate(observations, base_rates)
        model_errors, base_errors = _window_errors(holdout, predicted_key, realized_key, base_rates)
        low, high = bootstrap_skill(model_errors, base_errors)
        decision, reasons = decide(low, slope, len(observations), reliability)
        results[variant] = {
            "observations": len(observations),
            "brier": round(brier, 6),
            "base_brier": round(base_brier, 6),
            "skill": round(skill, 6),
            "skill_low": round(low, 6),
            "skill_high": round(high, 6),
            "slope": round(slope, 4),
            "intercept": round(intercept, 4),
            "reliability": reliability,
            "decision": decision,
            "reasons": reasons,
        }
    summary: dict[str, Any] = {
        "observations": len(ordered),
        "holdout": len(holdout),
        "variants": results,
    }
    # Главные метрики исправленного варианта дублируем на уровне горизонта: по ним читают артефакт.
    fixed = results.get("fixed")
    if fixed:
        summary["brier"] = fixed["brier"]
        summary["skill"] = fixed["skill"]
        summary["slope"] = fixed["slope"]
        summary["decision"] = fixed["decision"]
    return summary


def apply_coverage_rule(
    summary: Mapping[str, Any],
    coverage_rows: Sequence[Mapping[str, Any]],
    minimum: float = MIN_INSTRUMENT_COVERAGE,
) -> None:
    """Если хоть одна бумага когорты бедна данными, вывод по когорте не принимается.

    Правило фиксировано константой и не подбирается по результату: иначе вывод опирался бы
    на единственную ликвидную бумагу в когорте.
    """
    poor = [
        row for row in coverage_rows
        if row.get("windows") and float(row.get("share", 0.0)) < minimum
    ]
    if not poor:
        return
    reason = "покрытие ниже минимума " + ", ".join(
        f"{row['instrument']} {float(row['share']):.1%}" for row in poor
    )
    for variant in (summary.get("variants") or {}).values():
        variant["decision"] = "hidden"
        variant["reasons"] = list(variant.get("reasons") or []) + [reason]
    if "decision" in summary:
        summary["decision"] = "hidden"


def _base_rates(rows: Sequence[Mapping[str, Any]], realized_key: str) -> dict[int, float]:
    rates: dict[int, float] = {}
    for ticks in TICK_GRID:
        values = [int(row[realized_key][ticks]) for row in rows]
        rates[ticks] = sum(values) / len(values) if values else 0.0
    return rates


# ── Прогон ───────────────────────────────────────────────────────────────────────────


# START_CONTRACT: run
#   PURPOSE: Провести замер по когортам, посчитать метрики и записать артефакт JSON.
#   INPUTS: { cohorts: Mapping[str, Sequence[str]] - когорты бумаг, start/end: datetime,
#             horizons: Sequence[int], output: Path - путь артефакта, cache: Path | None - кэш свечей }
#   OUTPUTS: { dict - артефакт с метриками и решениями }
#   SIDE_EFFECTS: [HTTP-вызовы к MCP, запись файла артефакта]
# END_CONTRACT: run
async def run(
    cohorts: Mapping[str, Sequence[str]],
    start: datetime,
    end: datetime,
    horizons: Sequence[int],
    output: Path,
    cache: Path | None = None,
    variants: Sequence[str] = VARIANTS,
) -> dict[str, Any]:
    cached: dict[str, list[dict[str, Any]]] = (
        json.loads(cache.read_text(encoding="utf-8")) if cache and cache.is_file() else {}
    )
    fetched: dict[str, list[dict[str, Any]]] = {}
    client = MCPClient(Settings.from_env(env_file=REPO_ROOT / ".env"))
    artifact: dict[str, Any] = {"period": {"from": _iso(start), "to": _iso(end)}, "cohorts": []}
    try:
        for name, instruments in cohorts.items():
            cohort: dict[str, Any] = {"name": name, "instruments": list(instruments)}
            records: dict[str, list[dict[str, Any]]] = {str(h): [] for h in horizons}
            coverage: dict[str, list[dict[str, Any]]] = {str(h): [] for h in horizons}
            for instrument in instruments:
                points = [_candle_from_dict(item) for item in cached.get(instrument, [])]
                failed_chunks = 0
                if not points:
                    points, failed_chunks = await load_candles(client, instrument, start, end)
                    fetched[instrument] = [_candle_to_dict(point) for point in points]
                    if cache:
                        # Кэш пишем после каждой бумаги: прогон на тысячу запросов переживает обрыв.
                        # Сливаем со старым кэшем, иначе возобновлённый прогон потеряет ранее выкачанное.
                        _write_cache(cache, cached, fetched)
                if len(points) < max(horizons) + 2:
                    for horizon in horizons:
                        coverage[str(horizon)].append(
                            {
                                "instrument": instrument,
                                "windows": 0,
                                "share": 0.0,
                                "reason": "мало свечей",
                                "failed_days": failed_chunks,
                            }
                        )
                    continue
                tick = await load_tick_size(client, instrument)
                measured = measure_instrument(points, tick, horizons, variants=variants)
                for horizon in horizons:
                    records[str(horizon)].extend(measured["records"][str(horizon)])
                    coverage[str(horizon)].append(
                        {
                            "instrument": instrument,
                            "failed_days": failed_chunks,
                            **measured["coverage"][str(horizon)],
                        }
                    )
            cohort["horizons"] = {}
            for horizon in horizons:
                summary = summarize(records[str(horizon)], horizon, variants)
                apply_coverage_rule(summary, coverage[str(horizon)])
                cohort["horizons"][str(horizon)] = summary
            cohort["coverage"] = coverage
            artifact["cohorts"].append(cohort)
    finally:
        await client.close()

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
    if cache:
        _write_cache(cache, cached, fetched)
    return artifact


def _write_cache(path: Path, cached: Mapping[str, Any], fetched: Mapping[str, Any]) -> None:
    """Записать кэш свечей, сохранив то, что было прочитано из него ранее."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**cached, **fetched}, ensure_ascii=False), encoding="utf-8")


def _candle_to_dict(point: CandlePoint) -> dict[str, str]:
    """Свеча в JSON: кэш свечей делает прогон воспроизводимым без сети."""
    return {
        "at": point.at.isoformat(),
        "open": str(point.open),
        "high": str(point.high),
        "low": str(point.low),
        "close": str(point.close),
    }


def _candle_from_dict(item: Mapping[str, Any]) -> CandlePoint:
    return CandlePoint(
        at=datetime.fromisoformat(str(item["at"])),
        open=Decimal(str(item["open"])),
        high=Decimal(str(item["high"])),
        low=Decimal(str(item["low"])),
        close=Decimal(str(item["close"])),
    )


# ── CLI ──────────────────────────────────────────────────────────────────────────────


def _parse_cohorts(values: Iterable[str]) -> dict[str, list[str]]:
    cohorts: dict[str, list[str]] = {}
    for value in values:
        name, _, instruments = value.partition("=")
        if not name or not instruments:
            raise argparse.ArgumentTypeError(f"когорта должна быть name=ID,ID: {value!r}")
        cohorts[name] = [item.strip() for item in instruments.split(",") if item.strip()]
    return cohorts


# START_CONTRACT: main
#   PURPOSE: Разобрать аргументы, провести замер по когортам и напечатать период, покрытие и решения.
#   INPUTS: { argv: Sequence[str] | None - аргументы командной строки }
#   OUTPUTS: { int - код возврата }
#   SIDE_EFFECTS: [HTTP-вызовы к MCP, запись артефакта и кэша, вывод в stdout]
# END_CONTRACT: main
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Замер калибровки вероятности исполнения (C-007)")
    parser.add_argument("--from", dest="start", required=True, help="начало периода, YYYY-MM-DD")
    parser.add_argument("--to", dest="end", required=True, help="конец периода, YYYY-MM-DD")
    parser.add_argument("--cohort", action="append", default=[], help="когорта name=ID,ID, можно повторять")
    parser.add_argument("--horizons", default="5", help="горизонты в минутах через запятую")
    parser.add_argument("--output", required=True, help="путь артефакта JSON")
    parser.add_argument("--cache", default=None, help="кэш свечей JSON для офлайн-прогона")
    parser.add_argument(
        "--variants",
        default=",".join(VARIANTS),
        help="варианты расчёта: fixed, absolute, open_candle (по умолчанию все)",
    )
    args = parser.parse_args(argv)

    cohorts = _parse_cohorts(args.cohort)
    if not cohorts:
        parser.error("нужна хотя бы одна когорта --cohort")
    horizons = [int(item) for item in args.horizons.split(",") if item.strip()]
    chosen = [item.strip() for item in args.variants.split(",") if item.strip()]
    unknown = [item for item in chosen if item not in VARIANTS]
    if unknown or not chosen:
        parser.error(f"неизвестные варианты: {unknown or chosen}; допустимы {list(VARIANTS)}")
    start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)

    artifact = asyncio.run(
        run(
            cohorts,
            start,
            end,
            horizons,
            Path(args.output),
            Path(args.cache) if args.cache else None,
            chosen,
        )
    )
    period = artifact["period"]
    print(f"период {period['from']} — {period['to']}, варианты: {', '.join(chosen)}")
    for cohort in artifact["cohorts"]:
        coverage = cohort.get("coverage", {})
        for horizon, rows in coverage.items():
            total = sum(float(row.get("share", 0.0)) for row in rows) / len(rows) if rows else 0.0
            worst = min(rows, key=lambda row: float(row.get("share", 0.0))) if rows else None
            if worst is not None:
                print(
                    f"{cohort['name']} h={horizon}: покрытие в среднем {total:.1%}, "
                    f"минимум {worst['instrument']} {float(worst.get('share', 0.0)):.1%}"
                )
        for horizon, summary in cohort["horizons"].items():
            fixed = summary["variants"].get("fixed", {})
            print(
                f"{cohort['name']} h={horizon}: наблюдений {fixed.get('observations', 0)}, "
                f"skill {fixed.get('skill', 0):.4f} "
                f"[{fixed.get('skill_low', 0):.4f}, {fixed.get('skill_high', 0):.4f}], "
                f"наклон {fixed.get('slope', 0):.3f} → {fixed.get('decision', 'hidden')}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
