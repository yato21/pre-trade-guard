# START_MODULE_CONTRACT
#   PURPOSE: Белый список read-only инструментов MCP для оркестратора: описания, схемы аргументов
#     и проверка выбранного вызова до исполнения.
#   SCOPE: Каталог инструментов, объявления для модели, проверка имени и аргументов.
#     Исполнение вызовов и цикл — в M-LLM-ORCHESTRATOR.
#   DEPENDS: none
#   LINKS: M-LLM-ORCHESTRATOR, V-M-LLM-ORCHESTRATOR
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   ToolSpec - описание инструмента: имя, назначение и схема аргументов
#   CatalogError - вызов отклонён: инструмент вне каталога или аргументы не подходят
#   MAX_CATALOG_SIZE - предел числа инструментов в каталоге
#   FORBIDDEN_ACTIONS - части имён, запрещённые в каталоге: действия с эффектами
#   TOOL_CATALOG - курируемый список read-only инструментов
#   catalog_declarations - объявления инструментов для модели
#   catalog_names - имена инструментов каталога
#   validate_call - проверить вызов по каталогу и вернуть нормализованные аргументы
# END_MODULE_MAP
"""Каталог инструментов, которые оркестратор вправе показать модели.

Каталог намеренно короткий и только read-only: инструменты MCP по дизайну управляются моделью,
а операции с побочными эффектами (создание, отмена, замена заявки, пополнение счёта) в него не
попадают вовсе. Модель знает только то, что объявлено здесь; всё остальное отклоняется до
исполнения.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Предел размера каталога: вендоры рекомендуют держать набор инструментов небольшим,
# потому что точность выбора падает с ростом набора, а объявления тарифицируются в каждом запросе.
MAX_CATALOG_SIZE = 20

# Действия с эффектами: инструмент с таким словом в имени в каталог не попадает.
FORBIDDEN_ACTIONS: tuple[str, ...] = (
    "create",
    "delete",
    "edit",
    "cancel",
    "replace",
    "close",
    "deposit",
    "withdraw",
    "post",
    "send",
    "pay",
)


class CatalogError(RuntimeError):
    """Вызов отклонён: инструмент вне каталога или аргументы не соответствуют схеме."""


@dataclass(frozen=True)
class ToolSpec:
    """Инструмент каталога: имя, назначение и схема аргументов в стиле JSON Schema."""

    name: str
    description: str
    properties: dict[str, dict[str, Any]] = field(default_factory=dict)
    required: tuple[str, ...] = ()

    def declaration(self) -> dict[str, Any]:
        """Объявление в формате OpenAI function calling."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.properties,
                    "required": list(self.required),
                    "additionalProperties": False,
                },
            },
        }


def _instrument(description: str) -> dict[str, dict[str, Any]]:
    return {"instrumentId": {"type": "string", "description": description}}


TOOL_CATALOG: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="invest_get_share",
        description="Параметры акции: лот, шаг цены, площадка, доступность торгов. Только данные, без сделок.",
        properties=_instrument("Идентификатор бумаги вида TICKER_CLASS, например SBER_TQBR"),
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_bond",
        description="Параметры облигации: лот, шаг цены, номинал, дата погашения.",
        properties=_instrument("Идентификатор облигации вида TICKER_CLASS"),
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_asset",
        description="Карточка актива: тип, сектор, страна, валюта расчётов.",
        properties={"id": {"type": "string", "description": "Идентификатор актива"}},
        required=("id",),
    ),
    ToolSpec(
        name="invest_get_orderbook",
        description="Стакан на момент запроса: цены и объёмы по уровням.",
        properties={
            "instrumentId": {"type": "string", "description": "Идентификатор бумаги"},
            "depth": {"type": "integer", "description": "Сколько уровней вернуть, от 1 до 50"},
        },
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_last_trades",
        description="Последние сделки: цена, объём, время. Показывает, торгуется ли бумага сейчас.",
        properties=_instrument("Идентификатор бумаги"),
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_candles",
        description="Свечи за период: волатильность и размах цены за интервал.",
        properties={
            "instrumentId": {"type": "string", "description": "Идентификатор бумаги"},
            "interval": {"type": "string", "description": "Интервал свечей, например CANDLE_INTERVAL_1_MIN"},
            "from": {"type": "string", "description": "Начало периода в ISO 8601 UTC"},
            "to": {"type": "string", "description": "Конец периода в ISO 8601 UTC"},
        },
        required=("instrumentId", "interval", "to"),
    ),
    ToolSpec(
        name="invest_get_trading_statuses",
        description="Статус торгов по бумаге: идут ли торги и доступна ли бумага для сделок.",
        properties=_instrument("Идентификатор бумаги"),
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_trading_schedule",
        description="Расписание торгов биржи: когда площадка открыта.",
        properties={
            "exchange": {"type": "string", "description": "Имя биржи"},
            "from": {"type": "string", "description": "Начало периода в ISO 8601 UTC"},
            "to": {"type": "string", "description": "Конец периода в ISO 8601 UTC"},
        },
        required=("exchange",),
    ),
    ToolSpec(
        name="invest_get_portfolio",
        description="Портфель клиента по счёту: бумаги и их количество.",
        properties={"accountId": {"type": "string", "description": "Идентификатор счёта"}},
        required=("accountId",),
    ),
    ToolSpec(
        name="invest_get_positions",
        description="Позиции клиента по счёту: количество и заблокированное количество.",
        properties={"accountId": {"type": "string", "description": "Идентификатор счёта"}},
        required=("accountId",),
    ),
    ToolSpec(
        name="invest_get_broker_account_margin",
        description="Маржа по счёту: доступные средства и обеспечение.",
        properties={"accountId": {"type": "string", "description": "Идентификатор счёта"}},
        required=("accountId",),
    ),
    ToolSpec(
        name="invest_get_risk_rates",
        description="Ставки риска: сколько обеспечения требует бумага.",
        properties=_instrument("Идентификатор бумаги"),
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_share_dividends",
        description="Дивиденды по акции: даты и размеры выплат.",
        properties={
            "instrumentId": {"type": "string", "description": "Идентификатор бумаги"},
            "from": {"type": "string", "description": "Начало периода в ISO 8601 UTC"},
            "to": {"type": "string", "description": "Конец периода в ISO 8601 UTC"},
        },
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_bond_events",
        description="События облигации: купоны, оферты, погашение.",
        properties={
            "instrumentId": {"type": "string", "description": "Идентификатор облигации"},
            "from": {"type": "string", "description": "Начало периода в ISO 8601 UTC"},
            "to": {"type": "string", "description": "Конец периода в ISO 8601 UTC"},
        },
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_bond_accrued",
        description="Накопленный купонный доход облигации за период.",
        properties={
            "instrumentId": {"type": "string", "description": "Идентификатор облигации"},
            "from": {"type": "string", "description": "Начало периода в ISO 8601 UTC"},
            "to": {"type": "string", "description": "Конец периода в ISO 8601 UTC"},
        },
        required=("instrumentId",),
    ),
    ToolSpec(
        name="invest_get_user_info",
        description="Признаки клиента: квалификация и доступные типы инструментов.",
        properties={},
        required=(),
    ),
    ToolSpec(
        name="invest_get_order_price",
        description="Предварительный расчёт по заявке: комиссия и НКД при исполнении.",
        properties={
            "instrumentId": {"type": "string", "description": "Идентификатор бумаги"},
            "quantity": {"type": "integer", "description": "Количество лотов"},
            "price": {"type": "string", "description": "Цена заявки"},
            "direction": {"type": "string", "description": "Направление: buy или sell"},
        },
        required=("instrumentId", "quantity", "direction"),
    ),
)


def _assert_catalog_is_sane() -> None:
    if len(TOOL_CATALOG) > MAX_CATALOG_SIZE:
        raise CatalogError(
            f"Каталог не должен превышать {MAX_CATALOG_SIZE} инструментов, сейчас {len(TOOL_CATALOG)}"
        )
    for spec in TOOL_CATALOG:
        lowered = spec.name.lower()
        for action in FORBIDDEN_ACTIONS:
            if action in lowered:
                raise CatalogError(
                    f"Инструмент {spec.name} содержит действие с эффектом «{action}» и в каталог не входит"
                )


_assert_catalog_is_sane()


def catalog_declarations() -> list[dict[str, Any]]:
    """Объявления инструментов для запроса к модели."""
    return [spec.declaration() for spec in TOOL_CATALOG]


def catalog_names() -> tuple[str, ...]:
    return tuple(spec.name for spec in TOOL_CATALOG)


# START_CONTRACT: validate_call
#   PURPOSE: Проверить выбранный моделью вызов по каталогу и вернуть нормализованные аргументы.
#   INPUTS: { name: str - имя инструмента, arguments: Mapping | None - аргументы от модели }
#   OUTPUTS: { dict[str, Any] - аргументы, пригодные для вызова }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: validate_call
def validate_call(name: str, arguments: Any = None) -> dict[str, Any]:
    if not isinstance(name, str) or not name:
        raise CatalogError("Имя инструмента пустое")
    spec = next((item for item in TOOL_CATALOG if item.name == name), None)
    if spec is None:
        raise CatalogError(f"Инструмент {name} не входит в каталог read-only")

    if arguments is None:
        raw: dict[str, Any] = {}
    elif isinstance(arguments, dict):
        raw = dict(arguments)
    else:
        raise CatalogError(f"Аргументы инструмента {name} не являются объектом")

    unknown = sorted(set(raw) - set(spec.properties))
    if unknown:
        raise CatalogError(f"Инструмент {name} не принимает поля: {', '.join(unknown)}")

    missing = [field_name for field_name in spec.required if field_name not in raw]
    if missing:
        raise CatalogError(f"Инструмент {name} требует поля: {', '.join(missing)}")

    for field_name, value in raw.items():
        expected = (spec.properties[field_name].get("type") or "").lower()
        if expected == "string" and not isinstance(value, str):
            raise CatalogError(f"Поле {field_name} инструмента {name} должно быть строкой")
        if expected == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
            raise CatalogError(f"Поле {field_name} инструмента {name} должно быть целым числом")
        if expected == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise CatalogError(f"Поле {field_name} инструмента {name} должно быть числом")
        if expected == "boolean" and not isinstance(value, bool):
            raise CatalogError(f"Поле {field_name} инструмента {name} должно быть логическим")
    return raw
