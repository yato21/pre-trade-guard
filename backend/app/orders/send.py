# START_MODULE_CONTRACT
#   PURPOSE: Отправка проверенной заявки в песочницу через invest_create_order с идемпотентностью.
#   SCOPE: Контракт POST /orders, повторная проверка цены по стакану, маппинг в MCP, разбор ответа.
#   DEPENDS: M-CHECK-SERVICE, M-MCP-CLIENT, M-PRICE-VALIDATION
#   LINKS: M-ORDER-SEND, V-M-ORDER-SEND
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   OrderRequest - заявка на отправку: поля /check плюс idempotencyKey и confirmMarginTrade
#   OrderInstrument - эхо инструмента: тикер, класс и UID, если известен
#   OrderResponse - ответ отправки: orderId, статус, эхо заявки и исполнение
#   OrderSender - сервис отправки с кэшем идемпотентности и файловым журналом ключей
#   ORDER_SCHEMA - имя JSON Schema ответа /orders
#   DAY - время жизни заявки в торговой сессии
#   build_order_arguments - аргументы invest_create_order из нормализованной заявки
#   price_type_for - тип цены по классу бумаги: пункты для облигаций, валюта для остальных
#   BOND_CLASS_PREFIXES - классы облигаций для выбора типа цены
#   PRICE_TYPE_POINT - цена облигации в пунктах
#   PRICE_TYPE_CURRENCY - цена акции или фонда в валюте расчётов
#   parse_order_result - ответ MCP в OrderResponse
# END_MODULE_MAP
"""Отправка заявки в песочницу.

Проверка перед отправкой повторяется на сервере: клиентский флаг «проверено» не доверенный,
а цена успевает уйти между карточкой и нажатием. Повтор с тем же idempotencyKey возвращает
сохранённый ответ и не создаёт вторую заявку.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from decimal import Decimal
from typing import Any, Mapping

from pydantic import Field, model_validator

from app.api.schemas import (
    ContractModel,
    Direction,
    InstrumentRef,
    Money,
    OrderType,
    format_money,
    validate_price_for_order_type,
)
from app.execution.price import validate_limit_price
from app.market.snapshot import parse_quotation
from app.mcp.client import MCPError, MCPThrottled, MCPTimeout, MCPUnavailable
from app.service.check_service import CheckService
from app.service.errors import OrderRejected, to_api_error

ORDER_SCHEMA = "orders.schema.json"
DAY = "TIME_IN_FORCE_DAY"
# Тип цены в заявке: облигации торгуются в пунктах (% от номинала), акции и фонды — в валюте.
# Без явного priceType брокер читает цену облигации как рубли и отклоняет её как «вне лимитов»
# (замер 30.11.2026: заявка по ОФЗ 26238 с ценой 50.83 отклонена, исполнение market — 508 ₽).
# Список классов совпадает с BOND_CLASS_PREFIXES из M-MARKET-SNAPSHOT; равенство проверяет тест.
BOND_CLASS_PREFIXES = ("TQOB", "TQCB", "TQOD")
PRICE_TYPE_POINT = "PRICE_TYPE_POINT"
PRICE_TYPE_CURRENCY = "PRICE_TYPE_CURRENCY"


class OrderRequest(ContractModel):
    account_id: str = Field(alias="accountId", min_length=1)
    instrument: InstrumentRef
    direction: Direction
    quantity: int = Field(gt=0)
    order_type: OrderType = Field(alias="orderType")
    price: Money | None = None
    idempotency_key: str = Field(alias="idempotencyKey", min_length=8, max_length=64)
    confirm_margin_trade: bool = Field(default=False, alias="confirmMarginTrade")

    @model_validator(mode="after")
    def _price_matches_order_type(self) -> "OrderRequest":
        validate_price_for_order_type(self.order_type, self.price)
        return self

    def check_request(self) -> Any:
        from app.api.schemas import CheckRequest

        return CheckRequest(
            accountId=self.account_id,
            instrument=self.instrument,
            direction=self.direction,
            quantity=self.quantity,
            orderType=self.order_type,
            price=self.price,
        )


class OrderInstrument(ContractModel):
    ticker: str = Field(min_length=1)
    class_code: str = Field(alias="classCode", min_length=1)
    instrument_uid: str = Field(default="", alias="instrumentUid")


class OrderResponse(ContractModel):
    contract_version: int = Field(default=1, alias="contractVersion")
    order_id: str = Field(alias="orderId", min_length=1)
    status: str = Field(min_length=1)
    instrument: OrderInstrument
    direction: Direction
    quantity: int = Field(ge=1)
    order_type: OrderType = Field(alias="orderType")
    price: Money | None = None
    executed_lots: int | None = Field(default=None, alias="executedLots", ge=0)
    executed_price: Money | None = Field(default=None, alias="executedPrice")
    commission: Money | None = None
    created_at: str = Field(alias="createdAt")
    warnings: list[str] = Field(default_factory=list)


# START_CONTRACT: build_order_arguments
#   PURPOSE: Собрать аргументы invest_create_order из нормализованной заявки.
#   INPUTS: { request: OrderRequest, instrument_id: str - TICKER_CLASSCODE или UID }
#   OUTPUTS: { dict[str, Any] - аргументы MCP }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: build_order_arguments
def price_type_for(class_code: str | None) -> str:
    """Тип цены по классу бумаги: облигации в пунктах, остальное в валюте расчётов."""
    return PRICE_TYPE_POINT if (class_code or "").upper().startswith(BOND_CLASS_PREFIXES) else PRICE_TYPE_CURRENCY


def build_order_arguments(request: OrderRequest, instrument_id: str) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "accountId": request.account_id,
        "instrumentId": instrument_id,
        "direction": "ORDER_DIRECTION_BUY" if request.direction == "buy" else "ORDER_DIRECTION_SELL",
        "orderType": {
            "limit": "ORDER_TYPE_LIMIT",
            "market": "ORDER_TYPE_MARKET",
            "bestprice": "ORDER_TYPE_BESTPRICE",
        }[request.order_type],
        "quantity": request.quantity,
        "timeInForce": DAY,
        "confirmMarginTrade": request.confirm_margin_trade,
    }
    if request.order_type == "limit" and request.price is not None:
        arguments["price"] = {"value": str(Decimal(request.price))}
        arguments["priceType"] = price_type_for(request.instrument.class_code)
    return arguments


def _quotation(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return parse_quotation(value)
    except Exception:
        return None


# START_CONTRACT: parse_order_result
#   PURPOSE: Разобрать ответ invest_create_order, не падая на необязательных полях.
#   INPUTS: { data: Mapping - ответ MCP, request: OrderRequest - отправленная заявка, created_at: str }
#   OUTPUTS: { OrderResponse - контракт ответа }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: parse_order_result
def parse_order_result(
    data: Mapping[str, Any], request: OrderRequest, created_at: str, instrument_uid: str = ""
) -> OrderResponse:
    payload: Mapping[str, Any] = data.get("order") if isinstance(data.get("order"), Mapping) else data
    order_id = str(payload.get("orderId") or payload.get("id") or "")
    if not order_id:
        raise OrderRejected("Брокер не вернул идентификатор заявки")
    status = str(
        payload.get("executionReportStatus")
        or payload.get("executionStatus")
        or payload.get("status")
        or "EXECUTION_REPORT_STATUS_NEW"
    )
    lots_raw = payload.get("lotsExecuted") or payload.get("executedLots")
    lots = int(lots_raw) if lots_raw is not None else None
    price_raw = payload.get("executedOrderPrice") or payload.get("executedPrice")
    commission_raw = payload.get("executedCommission") or payload.get("commission")
    price = _quotation(price_raw)
    commission = _quotation(commission_raw)
    return OrderResponse(
        orderId=order_id,
        status=status,
        instrument=OrderInstrument(
            ticker=request.instrument.ticker or "",
            classCode=request.instrument.class_code or "",
            instrumentUid=instrument_uid,
        ),
        direction=request.direction,
        quantity=request.quantity,
        orderType=request.order_type,
        price=request.price,
        executedLots=int(lots) if lots is not None else None,
        executedPrice=format_money(price) if price is not None and lots else None,
        commission=format_money(commission) if commission is not None else None,
        createdAt=created_at,
    )


# START_CONTRACT: OrderSender
#   PURPOSE: Проверить и отправить заявку, сохранив ответ по idempotencyKey.
#   INPUTS: { service: CheckService - расчётный сервис с клиентом MCP, clock: Callable - время }
#   OUTPUTS: { OrderResponse - ответ отправки }
#   SIDE_EFFECTS: [сетевые вызовы MCP, запись в кэш идемпотентности]
# END_CONTRACT: OrderSender
class OrderSender:
    def __init__(
        self,
        service: CheckService,
        *,
        clock: Any | None = None,
        store_path: Path | None = None,
    ) -> None:
        self._service = service
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._results: dict[str, OrderResponse] = {}
        self._fingerprints: dict[str, str] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._guard = asyncio.Lock()
        self._store_path = store_path
        if store_path is not None and store_path.exists():
            try:
                raw = json.loads(store_path.read_text(encoding="utf-8"))
                responses = raw.get("responses") if isinstance(raw, dict) else None
                if isinstance(responses, dict):
                    self._results = {
                        str(key): OrderResponse.model_validate(value)
                        for key, value in responses.items()
                        if isinstance(value, dict)
                    }
                    fingerprints = raw.get("fingerprints")
                    if isinstance(fingerprints, dict):
                        self._fingerprints = {str(key): str(value) for key, value in fingerprints.items()}
                else:
                    # Совместимость с файлом C-002: там хранился только словарь ответов.
                    self._results = {
                        str(key): OrderResponse.model_validate(value)
                        for key, value in raw.items()
                        if isinstance(value, dict)
                    }
            except (OSError, ValueError):
                self._results = {}
                self._fingerprints = {}

    @staticmethod
    def _fingerprint(request: OrderRequest) -> str:
        payload = request.model_dump(by_alias=True, mode="json")
        payload.pop("idempotencyKey", None)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _persist(self) -> None:
        if self._store_path is None:
            return
        self._store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "responses": {
                saved_key: value.model_dump(by_alias=True, mode="json")
                for saved_key, value in self._results.items()
            },
            "fingerprints": dict(self._fingerprints),
        }
        temporary = self._store_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self._store_path)

    async def _lock_for(self, key: str) -> asyncio.Lock:
        async with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[key] = lock
            return lock

    @staticmethod
    def _instrument_id(request: OrderRequest, checked: Any) -> str:
        if request.instrument.instrument_uid:
            return request.instrument.instrument_uid
        return f"{checked.instrument.ticker}_{checked.instrument.class_code}"

    @staticmethod
    def _validate_price(request: OrderRequest, checked: Any) -> None:
        if request.order_type != "limit" or request.price is None:
            return
        validate_limit_price(
            request.price,
            tick_size=checked.instrument.tick_size,
            limit_up=checked.book.limit_up,
            limit_down=checked.book.limit_down,
        )

    async def send(self, request: OrderRequest) -> OrderResponse:
        lock = await self._lock_for(request.idempotency_key)
        async with lock:
            fingerprint = self._fingerprint(request)
            saved = self._results.get(request.idempotency_key)
            if saved is not None:
                saved_fingerprint = self._fingerprints.get(request.idempotency_key)
                if saved_fingerprint is not None and saved_fingerprint != fingerprint:
                    raise OrderRejected("idempotencyKey уже использован для другой заявки")
                return saved
            checked = await self._service.check(request.check_request())
            self._validate_price(request, checked)
            instrument_id = self._instrument_id(request, checked)
            arguments = build_order_arguments(request, instrument_id)
            try:
                result = await self._service.client.call_tool("invest_create_order", arguments)
            except (MCPTimeout, MCPUnavailable, MCPThrottled):
                # Таймаут и недоступность остаются собой: их коды выбирает HTTP-слой, как и для /check.
                raise
            except MCPError as error:
                raise to_api_error(
                    error, label="Брокер отклонил заявку", mcp_error=OrderRejected
                ) from error
            created_at = self._clock().strftime("%Y-%m-%dT%H:%M:%SZ")
            response = parse_order_result(
                result.data, request, created_at, checked.instrument.instrument_uid
            )
            if response.status.endswith("REJECTED"):
                raise OrderRejected("Брокер отклонил заявку")
            self._results[request.idempotency_key] = response
            self._fingerprints[request.idempotency_key] = fingerprint
            self._persist()
            return response
