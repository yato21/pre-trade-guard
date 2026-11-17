# START_MODULE_CONTRACT
#   PURPOSE: Опрашивать invest_get_orderbook по расписанию и складывать снимки в SQLite.
#   SCOPE: Конфиг из env, async-цикл, нормализация стакана, обработка ошибок, heartbeat, graceful stop.
#           Схема и запись — в M-ORDERBOOK-STORE, транспорт — в M-MCP-CLIENT.
#   DEPENDS: M-MCP-CLIENT, M-MARKET-SNAPSHOT, M-ORDERBOOK-STORE
#   LINKS: M-ORDERBOOK-COLLECTOR, V-M-ORDERBOOK-COLLECTOR
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   CollectorConfig - настройки списка инструментов, интервала, глубины и пути БД
#   CollectorConfig.from_env - прочитать настройки из окружения и необязательного env-файла
#   PollResult - итог одного прохода: записано, дубли, ошибки
#   OrderBookCollector - цикл опроса и записи снимков
#   OrderBookCollector.poll_once - один проход по всем инструментам
#   OrderBookCollector.run - цикл до остановки с паузой между проходами
#   run_collector - CLI-обёртка с сигналами и закрытием ресурсов
#   DEFAULT_INSTRUMENTS - список инструментов по умолчанию
#   DEFAULT_INTERVAL_SECONDS - интервал опроса по умолчанию
#   DEFAULT_DEPTH - глубина стакана по умолчанию
#   DEFAULT_DB_PATH - путь SQLite по умолчанию
#   MAX_BACKOFF_SECONDS - предел паузы при полном отказе цикла
# END_MODULE_MAP
"""Сборщик стакана.

Одна MCP-сессия на процесс. Каждый цикл последовательно опрашивает инструменты; запись идёт
в SQLite одной транзакцией на снимок. Ошибка одного инструмента не останавливает остальные.
В лог попадают только идентификаторы инструментов, интервал и результат, но не токен.
"""

from __future__ import annotations

import asyncio
import os
import re
import signal
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from app.config import Settings, load_env_file
from app.logging_setup import configure_logging, get_logger
from app.market.snapshot import MarketError, normalize_orderbook
from app.mcp.client import MCPClient, MCPError
from app.collector.store import OrderBookStore

DEFAULT_INSTRUMENTS = ("RNFT_TQBR", "SBER_TQBR", "GAZP_TQBR")
DEFAULT_INTERVAL_SECONDS = 5.0
DEFAULT_DEPTH = 50
DEFAULT_DB_PATH = Path("artifacts/orderbook.sqlite")
MAX_BACKOFF_SECONDS = 60.0
_INSTRUMENT_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]*_[A-Z0-9._-]+$")


@dataclass(frozen=True)
class CollectorConfig:
    instruments: tuple[str, ...] = DEFAULT_INSTRUMENTS
    interval_seconds: float = DEFAULT_INTERVAL_SECONDS
    depth: int = DEFAULT_DEPTH
    db_path: Path = DEFAULT_DB_PATH

    # START_CONTRACT: CollectorConfig.from_env
    #   PURPOSE: Собрать настройки, не подставляя пустой список или отрицательный интервал.
    #   INPUTS: { env: Mapping | None - окружение, env_file: Path | None - необязательный .env }
    #   OUTPUTS: { CollectorConfig - настройки }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: CollectorConfig.from_env
    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        env_file: Path | None = None,
    ) -> "CollectorConfig":
        source: Mapping[str, str] = os.environ if env is None else env
        if env_file is not None:
            values = load_env_file(env_file)
            values.update(source)
            source = values

        raw_instruments = source.get("COLLECTOR_INSTRUMENTS", ",".join(DEFAULT_INSTRUMENTS))
        instruments = tuple(
            dict.fromkeys(item.strip().upper() for item in raw_instruments.split(",") if item.strip())
        )
        if not instruments:
            raise ValueError("COLLECTOR_INSTRUMENTS не может быть пустым")
        invalid = [item for item in instruments if not _INSTRUMENT_RE.fullmatch(item)]
        if invalid:
            raise ValueError(f"Некорректные идентификаторы инструментов: {invalid}")

        interval = float(source.get("COLLECTOR_INTERVAL_SECONDS", DEFAULT_INTERVAL_SECONDS))
        if interval <= 0:
            raise ValueError("COLLECTOR_INTERVAL_SECONDS должен быть положительным")
        depth = int(source.get("COLLECTOR_DEPTH", DEFAULT_DEPTH))
        if not 1 <= depth <= 50:
            raise ValueError("COLLECTOR_DEPTH должен быть от 1 до 50")

        raw_path = source.get("COLLECTOR_DB_PATH", str(DEFAULT_DB_PATH))
        return cls(
            instruments=instruments,
            interval_seconds=interval,
            depth=depth,
            db_path=Path(raw_path).expanduser(),
        )


@dataclass
class PollResult:
    recorded: int = 0
    duplicates: int = 0
    errors: int = 0

    @property
    def total(self) -> int:
        return self.recorded + self.duplicates + self.errors


@dataclass
class OrderBookCollector:
    client: MCPClient
    store: OrderBookStore
    config: CollectorConfig
    clock: Any = field(default=lambda: datetime.now(timezone.utc))
    log: Any = field(default_factory=lambda: get_logger("collector"))

    async def poll_once(self) -> PollResult:
        """Опросить все инструменты один раз; ошибки отдельных бумаг не прерывают проход."""
        result = PollResult()
        for instrument in self.config.instruments:
            try:
                response = await self.client.call_tool(
                    "invest_get_orderbook",
                    {"instrumentId": instrument, "depth": self.config.depth},
                    ttl_seconds=0,
                )
                received_at = self.clock()
                book = normalize_orderbook(response.data, depth=self.config.depth)
                inserted = self.store.write_snapshot(
                    instrument, book, received_at=received_at, raw=response.data
                )
                if inserted:
                    result.recorded += 1
                else:
                    result.duplicates += 1
            except (MCPError, MarketError, ValueError, OSError, TypeError) as error:
                result.errors += 1
                self.log.warning(
                    "collector_snapshot_error",
                    instrument=instrument,
                    error=str(error),
                )
            except Exception as error:  # noqa: BLE001 - цикл должен пережить неизвестный сбой одной бумаги
                result.errors += 1
                self.log.exception("collector_snapshot_unexpected", instrument=instrument, error=str(error))
        return result

    async def run(self, stop: asyncio.Event | None = None) -> None:
        """Крутить опрос до остановки; пауза начинается после полного прохода."""
        stop = stop or asyncio.Event()
        consecutive_failures = 0
        while not stop.is_set():
            result = await self.poll_once()
            if result.recorded + result.duplicates == 0 and result.errors > 0:
                consecutive_failures += 1
            else:
                consecutive_failures = 0
            delay = self.config.interval_seconds
            if consecutive_failures:
                delay = min(MAX_BACKOFF_SECONDS, self.config.interval_seconds * (2**consecutive_failures))
            self.log.info(
                "collector_cycle",
                recorded=result.recorded,
                duplicates=result.duplicates,
                errors=result.errors,
                delay_seconds=delay,
            )
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                continue


async def run_collector(
    *,
    config: CollectorConfig,
    settings: Settings,
    once: bool = False,
    log: Any | None = None,
) -> int:
    """Запустить один проход или цикл, всегда закрыть MCP-клиент и БД."""
    logger = log or get_logger("collector")
    store = OrderBookStore(config.db_path)
    client = MCPClient(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass
    try:
        collector = OrderBookCollector(client=client, store=store, config=config, log=logger)
        if once:
            result = await collector.poll_once()
            logger.info("collector_once", recorded=result.recorded, duplicates=result.duplicates, errors=result.errors)
            return 0 if result.recorded > 0 or result.duplicates > 0 else 1
        logger.info(
            "collector_started",
            instruments=list(config.instruments),
            interval_seconds=config.interval_seconds,
            depth=config.depth,
            db_path=str(config.db_path),
        )
        await collector.run(stop)
        return 0
    finally:
        await client.close()
        store.close()
        logger.info("collector_stopped")
