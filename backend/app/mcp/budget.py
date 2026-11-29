# START_MODULE_CONTRACT
#   PURPOSE: Бюджет запросов к сервису инструментов T-Invest: проверка заявки важнее поиска бумаги.
#   SCOPE: Только счёт в скользящем окне и отказ с задержкой. Сеть и кэш не трогает.
#   DEPENDS: none
#   LINKS: M-INSTRUMENT-CATALOG, M-MCP-CLIENT, V-M-INSTRUMENT-CATALOG
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   InstrumentsBudget - счётчик запросов сервиса инструментов в скользящем окне
#   InstrumentsBudgetExhausted - бюджет исчерпан, содержит retry_after
#   CHECK - приоритет проверки заявки: бюджет не уступает
#   SEARCH - приоритет поиска бумаги: своя доля, остаток достаётся проверке
#   WINDOW_SECONDS - длина окна, за которое считается бюджет
#   DEFAULT_INSTRUMENTS_PER_MINUTE - предел всех запросов сервиса в минуту
#   DEFAULT_SEARCH_PER_MINUTE - сколько из них может занять поиск бумаги
# END_MODULE_MAP
"""Бюджет запросов к сервису инструментов.

Зачем: сервис инструментов даёт 200 unary-запросов в минуту по gRPC и 100 по REST, причём лимит
считается суммарно по всем методам сервиса и по всем счетам пользователя (документация T-Invest,
«Лимитная политика»). Тот же лимит расходует проверка заявки: карточка бумаги, торговые статусы,
бренд. Поэтому поиск бумаги обязан уступать — он может сказать «попробуйте через N секунд», а
проверка обязана ответить целиком.

Правило простое: у поиска своя доля (`DEFAULT_SEARCH_PER_MINUTE`) строго меньше окна, поэтому он не
занимает его целиком; всё остальное достаётся проверке. Поиск может сказать «попробуйте через N
секунд», проверка — должна ответить целиком, но и она упирается в общий предел. Отказ не доходит до
брокера: вместо 429 от него клиент получает нашу ошибку с `Retry-After`.
"""

from __future__ import annotations

import math
import time
from collections import deque
from typing import Callable

WINDOW_SECONDS = 60.0
# Ниже паспортных значений брокера (100 REST-запросов в минуту): запас на всплески и на то,
# что часть запросов сервиса идёт мимо нашей проверки.
DEFAULT_INSTRUMENTS_PER_MINUTE = 90
DEFAULT_SEARCH_PER_MINUTE = 30

CHECK = "check"
SEARCH = "search"


class InstrumentsBudgetExhausted(RuntimeError):
    """Бюджет сервиса инструментов исчерпан: клиенту надо подождать retry_after секунд."""

    # START_CONTRACT: InstrumentsBudgetExhausted.__init__
    #   PURPOSE: Объяснить, какая доля бюджета исчерпана и через сколько секунд пробовать снова.
    #   INPUTS: { retry_after: float - секунды до освобождения окна, scope: str - чья доля }
    #   OUTPUTS: { InstrumentsBudgetExhausted - исключение с полями retry_after и scope }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: InstrumentsBudgetExhausted.__init__
    def __init__(self, retry_after: float, scope: str) -> None:
        super().__init__(f"бюджет сервиса инструментов исчерпан для «{scope}»")
        self.retry_after = max(1, int(math.ceil(retry_after)))
        self.scope = scope


class InstrumentsBudget:
    """Скользящее окно на минуту с раздельными долями проверки и поиска."""

    def __init__(
        self,
        per_minute: int = DEFAULT_INSTRUMENTS_PER_MINUTE,
        search_per_minute: int = DEFAULT_SEARCH_PER_MINUTE,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if per_minute < 1:
            raise ValueError("per_minute должен быть больше нуля")
        if not 0 <= search_per_minute < per_minute:
            # Строгое неравенство — не придирка: только оно гарантирует, что поиск, даже выбрав
            # всю свою долю, оставит проверке per_minute - search_per_minute запросов.
            raise ValueError(
                "доля поиска должна быть строго меньше общего бюджета: "
                "иначе поиск займёт окно проверки целиком"
            )
        self._per_minute = per_minute
        self._search_per_minute = search_per_minute
        self._clock = clock
        self._events: deque[float] = deque()
        self._search_events: deque[float] = deque()

    # START_CONTRACT: InstrumentsBudget.spend
    #   PURPOSE: Занять бюджет под запрос сервиса инструментов или отказать с задержкой.
    #   INPUTS: { priority: str - "check" (проверка) или "search" (поиск бумаги) }
    #   OUTPUTS: { None - бюджет занят }
    #   SIDE_EFFECTS: [изменяет счётчики окна]
    # END_CONTRACT: InstrumentsBudget.spend
    def spend(self, priority: str = CHECK) -> None:
        now = self._clock()
        self._trim(now)
        if priority == SEARCH:
            self._spend_search(now)
            return
        if len(self._events) >= self._per_minute:
            raise InstrumentsBudgetExhausted(self._retry_after(self._events, now), CHECK)
        self._events.append(now)

    def _spend_search(self, now: float) -> None:
        if len(self._events) >= self._per_minute:
            raise InstrumentsBudgetExhausted(self._retry_after(self._events, now), SEARCH)
        if len(self._search_events) >= self._search_per_minute:
            raise InstrumentsBudgetExhausted(self._retry_after(self._search_events, now), SEARCH)
        self._events.append(now)
        self._search_events.append(now)

    # START_CONTRACT: InstrumentsBudget.remaining
    #   PURPOSE: Показать остаток бюджета — для наблюдаемости и тестов.
    #   INPUTS: { priority: str - чья доля интересует }
    #   OUTPUTS: { int - сколько запросов ещё пройдёт в текущем окне }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: InstrumentsBudget.remaining
    def remaining(self, priority: str = CHECK) -> int:
        self._trim(self._clock())
        if priority == SEARCH:
            return max(0, min(self._search_per_minute - len(self._search_events), self._per_minute - len(self._events)))
        return max(0, self._per_minute - len(self._events))

    def _trim(self, now: float) -> None:
        for events in (self._events, self._search_events):
            while events and now - events[0] >= WINDOW_SECONDS:
                events.popleft()

    @staticmethod
    def _retry_after(events: deque[float], now: float) -> float:
        if not events:
            return WINDOW_SECONDS
        return max(0.0, WINDOW_SECONDS - (now - events[0]))
