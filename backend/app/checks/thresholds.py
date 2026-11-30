# START_MODULE_CONTRACT
#   PURPOSE: Держать пороги проверок из раздела Thresholds спеки в одном месте и без литералов в коде проверок.
#   SCOPE: Значения порогов и переопределение из окружения. Логика флагов — в M-PRETRADE-CHECKS.
#   DEPENDS: none
#   LINKS: M-PRETRADE-CHECKS, V-M-PRETRADE-CHECKS
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   Thresholds - пороги проскальзывания, концентрации, маржи, издержек, горизонта событий и аномалий
#   Thresholds.from_env - прочитать переопределения из окружения
#   DEFAULT_SLIPPAGE_INFO - порог внимания по проскальзыванию
#   DEFAULT_SLIPPAGE_WARNING - предупредительный порог по проскальзыванию
#   DEFAULT_SHARE_INFO - порог внимания по доле бумаги
#   DEFAULT_SHARE_WARNING - предупредительный порог по доле бумаги
#   DEFAULT_SECTOR_INFO - порог внимания по доле сектора
#   DEFAULT_SECTOR_WARNING - предупредительный порог по доле сектора
#   DEFAULT_SECTOR_LOOKUP_LIMIT - предел справочных вызовов по секторам
#   DEFAULT_MARGIN_WARNING - предупредительный порог достаточности
#   DEFAULT_MARGIN_INFO - порог внимания по достаточности
#   DEFAULT_COSTS_INFO - порог внимания по издержкам
#   DEFAULT_COSTS_WARNING - предупредительный порог по издержкам
#   DEFAULT_EVENT_HORIZON_DAYS - горизонт событий в торговых днях
#   DEFAULT_ANOMALY_SPREAD_MIN_BPS - нижняя граница спреда для аномалии
#   DEFAULT_ANOMALY_SPREAD_SKEW_FACTOR - во сколько раз спред шире обычного хода цены
#   DEFAULT_ANOMALY_PRICE_MOVE_SIGMA - порог движения цены в сигмах
#   DEFAULT_ANOMALY_EVENT_WINDOW_DAYS - окно близкого события для аномалии
#   DEFAULT_ANOMALY_DIVIDEND_WINDOW_DAYS - окно повода по дивиденду
# END_MODULE_MAP
"""Пороги проверок.

Значения повторяют раздел Thresholds спеки C-001-R2. Код флагов не содержит числовых порогов:
он получает этот объект, поэтому изменение порога не требует правки логики.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping

DEFAULT_SLIPPAGE_INFO = Decimal("3")
DEFAULT_SLIPPAGE_WARNING = Decimal("10")
DEFAULT_SHARE_INFO = Decimal("15")
DEFAULT_SHARE_WARNING = Decimal("25")
DEFAULT_SECTOR_INFO = Decimal("30")
DEFAULT_SECTOR_WARNING = Decimal("50")
# Предел справочных вызовов на один снимок счёта: секторы бумажных позиций.
# Три вызова на позицию (бумага → актив → бренд), с запасом на двадцать позиций: актив и бренд
# кешируются на час, поэтому повторные проверки почти не тратят бюджет.
DEFAULT_SECTOR_LOOKUP_LIMIT = 60
DEFAULT_MARGIN_WARNING = Decimal("1.5")
DEFAULT_MARGIN_INFO = Decimal("2.0")
DEFAULT_COSTS_INFO = Decimal("10")
DEFAULT_COSTS_WARNING = Decimal("30")
DEFAULT_EVENT_HORIZON_DAYS = 5
# Пороги аномалий: стартовые значения, меняются по замеру калибровки.
DEFAULT_ANOMALY_SPREAD_MIN_BPS = Decimal("5")
DEFAULT_ANOMALY_SPREAD_SKEW_FACTOR = Decimal("2")
DEFAULT_ANOMALY_PRICE_MOVE_SIGMA = Decimal("1.5")
DEFAULT_ANOMALY_EVENT_WINDOW_DAYS = 7
DEFAULT_ANOMALY_DIVIDEND_WINDOW_DAYS = 14


# START_CONTRACT: Thresholds
#   PURPOSE: Хранить пороги severity для пяти флагов.
#   INPUTS: { slippage_info, slippage_warning, share_info, share_warning, sector_info, sector_warning,
#             margin_warning, margin_info, costs_info, costs_warning, event_horizon_days }
#   OUTPUTS: { Thresholds - пороги }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: Thresholds
@dataclass(frozen=True)
class Thresholds:
    slippage_info: Decimal = DEFAULT_SLIPPAGE_INFO
    slippage_warning: Decimal = DEFAULT_SLIPPAGE_WARNING
    share_info: Decimal = DEFAULT_SHARE_INFO
    share_warning: Decimal = DEFAULT_SHARE_WARNING
    sector_info: Decimal = DEFAULT_SECTOR_INFO
    sector_warning: Decimal = DEFAULT_SECTOR_WARNING
    sector_lookup_limit: int = DEFAULT_SECTOR_LOOKUP_LIMIT
    margin_warning: Decimal = DEFAULT_MARGIN_WARNING
    margin_info: Decimal = DEFAULT_MARGIN_INFO
    costs_info: Decimal = DEFAULT_COSTS_INFO
    costs_warning: Decimal = DEFAULT_COSTS_WARNING
    event_horizon_days: int = DEFAULT_EVENT_HORIZON_DAYS
    anomaly_spread_min_bps: Decimal = DEFAULT_ANOMALY_SPREAD_MIN_BPS
    anomaly_spread_skew_factor: Decimal = DEFAULT_ANOMALY_SPREAD_SKEW_FACTOR
    anomaly_price_move_sigma: Decimal = DEFAULT_ANOMALY_PRICE_MOVE_SIGMA
    anomaly_event_window_days: int = DEFAULT_ANOMALY_EVENT_WINDOW_DAYS
    anomaly_dividend_window_days: int = DEFAULT_ANOMALY_DIVIDEND_WINDOW_DAYS

    # START_CONTRACT: Thresholds.from_env
    #   PURPOSE: Переопределить пороги переменными окружения с префиксом CHECKS_.
    #   INPUTS: { env: Mapping[str, str] | None - окружение, по умолчанию os.environ }
    #   OUTPUTS: { Thresholds - пороги }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: Thresholds.from_env
    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Thresholds":
        source = os.environ if env is None else env
        overrides: dict[str, object] = {}
        decimal_fields = (
            "slippage_info",
            "slippage_warning",
            "share_info",
            "share_warning",
            "sector_info",
            "sector_warning",
            "margin_warning",
            "margin_info",
            "costs_info",
            "costs_warning",
            "anomaly_spread_min_bps",
            "anomaly_spread_skew_factor",
            "anomaly_price_move_sigma",
        )
        for name in decimal_fields:
            raw = (source.get(f"CHECKS_{name.upper()}") or "").strip()
            if raw:
                overrides[name] = Decimal(raw)
        raw_days = (source.get("CHECKS_EVENT_HORIZON_DAYS") or "").strip()
        if raw_days:
            overrides["event_horizon_days"] = int(raw_days)
        anomaly_days = (source.get("CHECKS_ANOMALY_EVENT_WINDOW_DAYS") or "").strip()
        if anomaly_days:
            overrides["anomaly_event_window_days"] = int(anomaly_days)
        dividend_days = (source.get("CHECKS_ANOMALY_DIVIDEND_WINDOW_DAYS") or "").strip()
        if dividend_days:
            overrides["anomaly_dividend_window_days"] = int(dividend_days)
        sector_limit = (source.get("CHECKS_SECTOR_LOOKUP_LIMIT") or "").strip()
        if sector_limit:
            overrides["sector_lookup_limit"] = int(sector_limit)
        return cls(**overrides)  # type: ignore[arg-type]
