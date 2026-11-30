"""Тесты замера калибровки вероятности исполнения (C-007).

Проверяют методику, а не числа живого прогона: свеча решения не попадает в окно, окна с разрывами
исключаются, варианты с абсолютной ценой и незакрытой свечой отличаются от исправленного,
метрики и бутстрэп детерминированы, правило решения срабатывает по границам.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.tools.calibrate_probability import (
    BOOTSTRAP_BLOCK_WINDOWS,
    BOOTSTRAP_ITERATIONS,
    HOLDOUT_SHARE,
    MAX_GRID_K,
    RANGE_TOLERANCE,
    TICK_GRID,
    CandlePoint,
    Observation,
    _parse_cohorts,
    bootstrap_skill,
    build_windows,
    decide,
    evaluate,
    measure_instrument,
    summarize,
    window_reach,
)

TICK = Decimal("0.01")
START = datetime(2026, 11, 24, 7, 0, tzinfo=timezone.utc)


def series(prices: list[Decimal], *, lows: list[Decimal] | None = None, highs: list[Decimal] | None = None) -> list[CandlePoint]:
    """Построить минутный ряд из цен закрытия; экстремумы задаются отдельно, если нужны."""
    candles: list[CandlePoint] = []
    for index, close in enumerate(prices):
        low = lows[index] if lows is not None else close
        high = highs[index] if highs is not None else close
        candles.append(
            CandlePoint(
                at=START + timedelta(minutes=index),
                open=close,
                high=high,
                low=low,
                close=close,
            )
        )
    return candles


def test_build_windows_excludes_gaps() -> None:
    """Окно строится только из смежных минут; разрыв не даёт окна."""
    candles = series([Decimal("100")] * 6)
    candles = candles[:3] + [replace(item, at=item.at + timedelta(minutes=10)) for item in candles[3:]]

    windows, gaps = build_windows(candles, 2)

    assert len(windows) == 2, "окна собираются только из непрерывных участков"
    assert gaps == {"short": 0, "long": 1}, "длинный разрыв — перерыв между сессиями"
    assert [w.at.hour for w in windows] == [7, 7]


def test_build_windows_separates_short_gap_from_session_break() -> None:
    """Короткий разрыв похож на потерю данных, длинный — на перерыв: их нельзя смешивать."""
    candles = series([Decimal("100")] * 4)
    short = candles[:2] + [replace(item, at=item.at + timedelta(minutes=3)) for item in candles[2:]]
    long = candles[:2] + [replace(item, at=item.at + timedelta(minutes=180)) for item in candles[2:]]

    _, short_gaps = build_windows(short, 1)
    _, long_gaps = build_windows(long, 1)

    assert short_gaps["short"] >= 1 and short_gaps["long"] == 0
    assert long_gaps["long"] >= 1 and long_gaps["short"] == 0


def test_window_excludes_decision_candle() -> None:
    """Свеча решения не входит в окно: её экстремум не может считаться исполнением."""
    prices = [Decimal("100")] * 8
    lows = [Decimal("99")] + [Decimal("99.99")] * 7  # у свечи решения низ пробивает уровень
    candles = series(prices, lows=lows)

    windows, _ = build_windows(candles, 3)

    assert windows, "окна должны построиться"
    assert windows[0].lowest == Decimal("99.99"), "в окне должен быть минимум последующих свечей"


def test_window_reach_buy_and_sell() -> None:
    """Достижимость: для покупки считается падение до уровня, для продажи — рост."""
    prices = [Decimal("100")] * 4
    lows = [Decimal("100"), Decimal("100"), Decimal("99.90"), Decimal("99.80")]
    highs = [Decimal("100"), Decimal("100"), Decimal("100.20"), Decimal("100.30")]
    candles = series(prices, lows=lows, highs=highs)
    windows, _ = build_windows(candles, 2)
    window = windows[0]

    assert window_reach(window, "buy", 5, TICK) == 1, "падение на 10 тиков покрывает лимит в 5"
    assert window_reach(window, "buy", 25, TICK) == 0, "падения на 25 тиков не было"
    assert window_reach(window, "sell", 10, TICK) == 1, "рост на 20 тиков покрывает лимит в 10"
    assert window_reach(window, "sell", 25, TICK) == 0, "роста на 25 тиков не было"


def test_open_candle_variant_sees_the_leak() -> None:
    """Вариант с незакрытой свечой засчитывает экстремум свечи решения — это и есть старая ошибка.

    Проверяем по конкретным окнам: у свечи решения низ пробивает уровень, у последующих свечей — нет.
    """
    prices = [Decimal("100")] * 12
    lows = [Decimal("99.50") if index % 2 == 0 else Decimal("99.99") for index in range(12)]
    candles = series(prices, lows=lows)

    measured = measure_instrument(candles, TICK, [1], side="buy")
    records = measured["records"]["1"]
    assert records, "должны быть наблюдения"

    checked = 0
    for row in records:
        decision_minute = int((datetime.fromisoformat(row["at"]) - START).total_seconds() // 60)
        if decision_minute % 2 == 0:
            assert row["realized_fixed"][5] == 0, "последующая свеча уровень не пробивает"
            assert row["realized_open_candle"][5] == 1, "свеча решения пробивает уровень — это утечка"
            checked += 1
    assert checked >= 2, "нужно несколько окон с утечкой, чтобы проверка была содержательной"


def test_absolute_variant_uses_current_level() -> None:
    """Вариант с абсолютной ценой считает от текущего уровня, а не от начала окна: числа расходятся."""
    falling = [Decimal(100 - index) for index in range(40)]
    candles = series(falling)

    measured = measure_instrument(candles, TICK, [2], side="buy")
    records = measured["records"]["2"]
    last = records[-1]

    assert last["predicted_absolute"] != last["predicted_fixed"], (
        "на падающем ряде абсолютный уровень обязан давать другие вероятности"
    )
    # История была выше текущей цены, поэтому «исторический минимум не выше текущей цены минус
    # расстояние» почти никогда не выполняется: абсолютный вариант систематически занижает.
    assert last["predicted_absolute"][10] < last["predicted_fixed"][10]


def test_measurement_is_deterministic() -> None:
    """Повторный прогон на тех же свечах даёт ровно те же числа."""
    import math

    prices = [Decimal(str(round(100 + math.sin(index / 7) * 2, 2))) for index in range(120)]
    candles = series(prices)

    first = json.dumps(measure_instrument(candles, TICK, [5, 15], side="buy"), sort_keys=True)
    second = json.dumps(measure_instrument(candles, TICK, [5, 15], side="buy"), sort_keys=True)

    assert first == second


def test_summarize_reports_holdout_and_variants() -> None:
    """Сводка считает отложенную часть и метрики по каждому варианту отдельно."""
    import math

    prices = [Decimal(str(round(100 + math.sin(index / 5) * 1.5, 2))) for index in range(400)]
    candles = series(prices)
    measured = measure_instrument(candles, TICK, [5], side="buy")

    summary = summarize(measured["records"]["5"], 5)

    assert summary["observations"] == len(measured["records"]["5"])
    assert summary["holdout"] > 0
    assert set(summary["variants"]) == {"fixed", "absolute", "open_candle"}
    for variant in summary["variants"].values():
        assert variant["skill_low"] <= variant["skill_high"]
        assert variant["decision"] in {"candidate", "hidden"}


def test_perfect_predictions_pass_the_rule() -> None:
    """Идеальные предсказания дают Brier 0, skill 1, наклон 1 и решение «кандидат».

    Первые 70% времени намеренно шумные: они задают базовую частоту. Если база окажется идеальной,
    skill вырождается в неопределённость, и проверять на ней нечего.
    """
    records = []
    for index in range(700):
        noisy = index < int(700 * (1 - HOLDOUT_SHARE))
        realized = index % 2 if noisy else (1 if index % 2 == 0 else 0)
        predicted = {ticks: (1.0 if ticks <= 3 else 0.0) for ticks in TICK_GRID}
        if noisy:
            realized_map = {ticks: index % 2 for ticks in TICK_GRID}
        else:
            realized_map = {ticks: (1 if ticks <= 3 else 0) for ticks in TICK_GRID}
        records.append(
            {
                "at": (START + timedelta(minutes=5 * index)).isoformat(),
                "ticks": TICK_GRID,
                "predicted_fixed": predicted,
                "predicted_absolute": predicted,
                "realized_fixed": realized_map,
                "realized_open_candle": realized_map,
            }
        )

    summary = summarize(records, 5)
    fixed = summary["variants"]["fixed"]

    assert fixed["brier"] == pytest.approx(0.0, abs=1e-9)
    assert fixed["skill"] == pytest.approx(1.0, abs=1e-9)
    assert fixed["slope"] == pytest.approx(1.0, abs=1e-6)
    assert fixed["decision"] == "candidate"


def test_evaluate_detects_overconfidence() -> None:
    """Переоценка уверенности видна по наклону меньше единицы."""
    observations = [
        Observation(horizon_minutes=5, ticks=0, predicted=0.9, realized=0, at=START),
        Observation(horizon_minutes=5, ticks=0, predicted=0.9, realized=1, at=START),
        Observation(horizon_minutes=5, ticks=0, predicted=0.1, realized=0, at=START),
        Observation(horizon_minutes=5, ticks=0, predicted=0.1, realized=0, at=START),
    ]

    _, _, _, slope, _, _ = evaluate(observations, {0: 0.5})

    assert slope < 1.0


def test_bootstrap_is_deterministic() -> None:
    """Бутстрэп воспроизводим: два вызова на одних суммах ошибок дают одинаковый интервал."""
    model = [((index % 5) / 5 - (1 if index % 3 else 0)) ** 2 for index in range(300)]
    base = [(0.4 - (1 if index % 3 else 0)) ** 2 for index in range(300)]

    first = bootstrap_skill(model, base)
    second = bootstrap_skill(model, base)

    assert first == second
    assert first[0] <= first[1]


def test_bootstrap_work_grows_linearly_with_sample_size(monkeypatch: pytest.MonkeyPatch) -> None:
    """Работа бутстрэпа не зависит от часов: фиксированные итерации × число блоков.

    Гейт по времени ломался на медленных CI-раннерах. Здесь считается число обращений
    к генератору: на больших выборках оно растёт линейно по n, а не квадратично.
    """
    from app.tools import calibrate_probability as module

    calls = {"count": 0}
    original = module.DeterministicRandom.next_int

    def counted(self, limit: int) -> int:
        calls["count"] += 1
        return original(self, limit)

    monkeypatch.setattr(module.DeterministicRandom, "next_int", counted)

    def measured(count: int) -> int:
        calls["count"] = 0
        low, high = bootstrap_skill([0.2] * count, [0.3] * count)
        assert low <= high
        return calls["count"]

    small = measured(BOOTSTRAP_BLOCK_WINDOWS * 100)
    large = measured(BOOTSTRAP_BLOCK_WINDOWS * 400)

    expected_small = BOOTSTRAP_ITERATIONS * 100
    assert small == expected_small, "итерации фиксированы и не зависят от n"
    assert large == BOOTSTRAP_ITERATIONS * 400, "число блоков растёт линейно по n"


def test_decide_thresholds() -> None:
    """Правило решения срабатывает по каждой границе из спеки."""
    good_bins = [{"low": 0.2, "high": 0.4, "count": 100.0, "predicted": 0.3, "realized": 0.32}]

    assert decide(0.05, 1.0, 10_000, good_bins)[0] == "candidate"
    assert decide(0.05, 1.0, 10, good_bins)[0] == "hidden", "мало наблюдений"
    assert decide(0.0, 1.0, 10_000, good_bins)[0] == "hidden", "нулевая нижняя граница"
    assert decide(0.05, 1.5, 10_000, good_bins)[0] == "hidden", "наклон вне диапазона"

    bad_bins = [
        {"low": 0.2, "high": 0.4, "count": 100.0, "predicted": 0.3, "realized": 0.3 - RANGE_TOLERANCE - 0.01}
    ]
    assert decide(0.05, 1.0, 10_000, bad_bins)[0] == "hidden", "врёт в рабочем бине"


def test_summarize_scores_only_the_last_third() -> None:
    """Метрики считаются по последним 30% времени: шум в начале на оценку не влияет."""
    records = []
    for index in range(1000):
        late = index >= 700
        predicted = 1.0 if late else 0.5
        realized = 1 if late else index % 2  # в начале предсказание 0,5 против факта — шум
        records.append(
            {
                "at": (START + timedelta(minutes=index)).isoformat(),
                "ticks": TICK_GRID,
                "predicted_fixed": {ticks: predicted for ticks in TICK_GRID},
                "predicted_absolute": {ticks: predicted for ticks in TICK_GRID},
                "realized_fixed": {ticks: realized for ticks in TICK_GRID},
                "realized_open_candle": {ticks: realized for ticks in TICK_GRID},
            }
        )

    summary = summarize(records, 5)

    assert summary["holdout"] == 300
    assert summary["variants"]["fixed"]["brier"] == pytest.approx(0.0, abs=1e-9), (
        "на отложенной части предсказание совпадает с фактом"
    )


def test_summarize_puts_headline_metrics_on_horizon_level() -> None:
    """Команда верификации из плана читает brier, skill и наклон на уровне горизонта."""
    records = [
        {
            "at": (START + timedelta(minutes=index)).isoformat(),
            "ticks": TICK_GRID,
            "predicted_fixed": {ticks: (1.0 if index % 3 else 0.0) for ticks in TICK_GRID},
            "predicted_absolute": {ticks: 0.5 for ticks in TICK_GRID},
            "realized_fixed": {ticks: (1 if index % 3 else 0) for ticks in TICK_GRID},
            "realized_open_candle": {ticks: (1 if index % 3 else 0) for ticks in TICK_GRID},
        }
        for index in range(600)
    ]

    summary = summarize(records, 5)

    assert {"brier", "skill", "slope", "decision"} <= set(summary)
    assert summary["brier"] == summary["variants"]["fixed"]["brier"]


def test_coverage_rule_cancels_the_cohort_conclusion() -> None:
    """Бедная данными бумага отменяет вывод по всей когорте, а не растворяется в среднем."""
    from app.tools.calibrate_probability import apply_coverage_rule

    summary = {"variants": {"fixed": {"decision": "candidate", "reasons": []}}, "decision": "candidate"}
    coverage = [
        {"instrument": "GOOD_TQBR", "windows": 1000, "share": 0.7},
        {"instrument": "THIN_TQBR", "windows": 10, "share": 0.05},
    ]

    apply_coverage_rule(summary, coverage)

    assert summary["decision"] == "hidden"
    assert summary["variants"]["fixed"]["decision"] == "hidden"
    assert any("THIN_TQBR" in reason for reason in summary["variants"]["fixed"]["reasons"])


def test_parse_cohorts_requires_name_and_instruments() -> None:
    """Когорта задаётся как name=ID,ID; иначе CLI сообщает об ошибке."""
    import argparse

    assert _parse_cohorts(["blue=SBER_TQBR,GAZP_TQBR"]) == {"blue": ["SBER_TQBR", "GAZP_TQBR"]}
    with pytest.raises(argparse.ArgumentTypeError):
        _parse_cohorts(["broken"])


class _StubMCP:
    """Заглушка MCP: записывает аргументы вызова и отдаёт заготовленные ответы."""

    def __init__(self, answers: dict[str, dict]) -> None:
        self._answers = answers
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name: str, arguments: dict) -> object:
        self.calls.append((name, arguments))
        if name not in self._answers:
            raise RuntimeError(f"нет ответа для {name}")
        from types import SimpleNamespace

        return SimpleNamespace(data=self._answers[name])


async def test_tick_size_requests_market_data_view() -> None:
    """Шаг цены приходит только в MARKET_DATA: запрос обязан просить эту секцию."""
    from app.tools.calibrate_probability import load_tick_size

    client = _StubMCP({"invest_get_share": {"instrument": {"minPriceIncrement": {"value": "0.01"}}}})

    tick = await load_tick_size(client, "SBER_TQBR")  # type: ignore[arg-type]

    assert tick == Decimal("0.01")
    name, arguments = client.calls[0]
    assert name == "invest_get_share"
    assert arguments["responseView"] == ["MARKET_DATA"]


async def test_tick_size_falls_back_to_bond() -> None:
    """Если акция шаг не отдала, инструмент следующий: облигация."""
    from app.tools.calibrate_probability import load_tick_size

    client = _StubMCP(
        {
            "invest_get_share": {"instrument": {"lot": 1}},
            "invest_get_bond": {"instrument": {"minPriceIncrement": {"value": "0.001"}}},
        }
    )

    tick = await load_tick_size(client, "SU26243RMFS4_TQOB")  # type: ignore[arg-type]

    assert tick == Decimal("0.001")
    assert [name for name, _ in client.calls] == ["invest_get_share", "invest_get_bond"]


class _FlakyMCP:
    """Заглушка, которая падает заданное число раз, а затем отвечает."""

    def __init__(self, failures: int, payload: dict) -> None:
        self._left = failures
        self._payload = payload
        self.attempts = 0

    async def call_tool(self, name: str, arguments: dict) -> object:
        from types import SimpleNamespace

        self.attempts += 1
        if self._left > 0:
            self._left -= 1
            from app.mcp.client import MCPTimeout

            raise MCPTimeout("нет ответа")
        return SimpleNamespace(data=self._payload)


async def test_load_candles_retries_transient_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    """Сетевой сбой отдельного запроса не обнуляет замер: попытки повторяются."""
    from app.tools import calibrate_probability as module

    monkeypatch.setattr(module, "MCP_RETRY_BACKOFF_SECONDS", 0.0)
    client = _FlakyMCP(failures=2, payload={"candles": []})

    points, failed = await module.load_candles(client, "SBER_TQBR", START, START + timedelta(days=1))  # type: ignore[arg-type]

    assert points == []
    assert failed == 0, "после повторов сутки считаются загруженными"
    assert client.attempts == 3, "две неудачи и успешная попытка"


async def test_load_candles_counts_failed_days_instead_of_aborting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Если сутки не загрузились после всех попыток, они считаются пропущенными, а не падением."""
    from app.tools import calibrate_probability as module

    monkeypatch.setattr(module, "MCP_RETRY_BACKOFF_SECONDS", 0.0)
    client = _FlakyMCP(failures=10, payload={"candles": []})

    points, failed = await module.load_candles(client, "SBER_TQBR", START, START + timedelta(days=2))  # type: ignore[arg-type]

    assert points == []
    assert failed == 2, "обе суток отмечены пропущенными"


def test_cache_write_keeps_previously_cached_instruments(tmp_path) -> None:
    """Возобновлённый прогон не должен терять бумаги, выкачанные до обрыва."""
    from app.tools.calibrate_probability import _write_cache

    path = tmp_path / "cache.json"
    cached = {"SBER_TQBR": [{"at": "2026-09-01T07:00:00+00:00", "open": "1", "high": "1", "low": "1", "close": "1"}]}
    fetched = {"GAZP_TQBR": [{"at": "2026-09-01T07:00:00+00:00", "open": "2", "high": "2", "low": "2", "close": "2"}]}

    _write_cache(path, cached, fetched)

    assert json.loads(path.read_text(encoding="utf-8")).keys() == {"SBER_TQBR", "GAZP_TQBR"}


def test_leaked_window_does_not_depend_on_input_order() -> None:
    """Помощник ищет свечу решения по времени: порядок входа не должен менять окно."""
    import random as system_random

    from app.tools.calibrate_probability import _leaked_window

    prices = [Decimal("100")] * 10
    lows = [Decimal("99.50") if index % 3 == 0 else Decimal("99.99") for index in range(10)]
    candles = series(prices, lows=lows)
    windows, _ = build_windows(candles, 2)

    shuffled = list(candles)
    system_random.Random(7).shuffle(shuffled)

    for window in windows:
        expected = _leaked_window(candles, window, 2)
        actual = _leaked_window(shuffled, window, 2)
        assert actual.lowest == expected.lowest
        assert actual.highest == expected.highest


def test_measure_instrument_is_order_independent() -> None:
    """Прогон по перемешанному ряду даёт те же наблюдения: ряд сортируется внутри."""
    import random as system_random

    prices = [Decimal(str(100 + index % 5)) for index in range(60)]
    candles = series(prices)
    shuffled = list(candles)
    system_random.Random(11).shuffle(shuffled)

    straight = measure_instrument(candles, TICK, [5], side="buy")
    mixed = measure_instrument(shuffled, TICK, [5], side="buy")

    assert json.dumps(straight, sort_keys=True) == json.dumps(mixed, sort_keys=True)
