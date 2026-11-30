# START_MODULE_CONTRACT
#   PURPOSE: Настроить structlog так, чтобы каждая запись была одной JSON-строкой в stdout.
#   SCOPE: Только конфигурация логирования. Бизнес-логика и форматирование цифр — вне модуля.
#   DEPENDS: none
#   LINKS: M-CHECK-API, V-M-CHECK-API
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   DEFAULT_LEVEL - уровень логирования по умолчанию
#   configure_logging - включить JSON-логи structlog
#   get_logger - логгер с привязкой к компоненту
# END_MODULE_MAP
"""JSON-логи без OpenTelemetry: на MVP достаточно stdout и structlog."""

from __future__ import annotations

import logging

import structlog

DEFAULT_LEVEL = "INFO"


# START_CONTRACT: configure_logging
#   PURPOSE: Перевести structlog и stdlib logging на JSON в stdout, идемпотентно.
#   INPUTS: { level: str - уровень логирования }
#   OUTPUTS: { None - конфигурация применяется глобально }
#   SIDE_EFFECTS: [меняет глобальную конфигурацию logging]
# END_CONTRACT: configure_logging
def configure_logging(level: str = DEFAULT_LEVEL) -> None:
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=numeric_level, format="%(message)s", force=True)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.PrintLoggerFactory(),
        # Не кэшируем логгер на первом использовании: иначе модульный логгер, впервые
        # вызванный до следующего configure_logging(), навсегда выпадает из захвата
        # structlog.testing.capture_logs() — тесты логов зависели от порядка и окружения.
        cache_logger_on_first_use=False,
    )


# START_CONTRACT: get_logger
#   PURPOSE: Отдать логгер с привязанным именем компонента.
#   INPUTS: { component: str - имя модуля или слоя }
#   OUTPUTS: { structlog.BoundLogger - логгер компонента }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: get_logger
def get_logger(component: str):
    return structlog.get_logger(component=component)
