# START_MODULE_CONTRACT
#   PURPOSE: Держать общие скаляры расчётов в одном месте: базисный пункт, ноль и сторона заявки.
#   SCOPE: Только константы. Расчёты живут в M-WALK-THE-BOOK, M-IS-DECOMPOSITION и M-MARKET-SNAPSHOT.
#   DEPENDS: none
#   LINKS: M-WALK-THE-BOOK, M-IS-DECOMPOSITION, M-MARKET-SNAPSHOT, M-PRETRADE-CHECKS, M-LLM-ORCHESTRATOR
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   BPS - множитель базисных пунктов: доля, умноженная на 10000
#   ZERO - нулевая величина для сравнений Decimal
#   Side - сторона заявки buy или sell
# END_MODULE_MAP
"""Общие скаляры расчётов.

Один владелец на все слои: BPS и ZERO были скопированы в каждый слой, а сторона заявки
объявлялась трижды. Контрактное имя направления остаётся в app.api.schemas.Direction.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

BPS = Decimal(10000)
ZERO = Decimal(0)
Side = Literal["buy", "sell"]
