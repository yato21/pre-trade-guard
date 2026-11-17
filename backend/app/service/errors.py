# START_MODULE_CONTRACT
#   PURPOSE: Описать ошибки контракта /check с кодами и HTTP-статусами из спеки.
#   SCOPE: Классы ошибок и сообщения. Маппинг в HTTP-ответ — в M-CHECK-API.
#   DEPENDS: none
#   LINKS: M-CHECK-SERVICE, M-CHECK-API, V-M-CHECK-API
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   ApiError - ошибка с кодом контракта и HTTP-статусом
#   ValidationFailed - INVALID_REQUEST 422
#   UnsupportedClass - UNSUPPORTED_INSTRUMENT_CLASS 422
#   InstrumentMissing - INSTRUMENT_NOT_FOUND 404
#   AccountMissing - ACCOUNT_NOT_FOUND 404
#   QualificationRestricted - QUALIFICATION_RESTRICTED 403 без чисел по бумаге
#   McpTimedOut - MCP_TIMEOUT 504
#   McpDown - MCP_UNAVAILABLE 503
#   PriceOutOfBounds - PRICE_OUT_OF_BOUNDS 422
#   OrderRejected - ORDER_REJECTED 409
#   InternalFailure - INTERNAL 500
#   STATUS_BY_CODE - HTTP-статусы кодов контракта
# END_MODULE_MAP
"""Ошибки контракта.

Тело 403 намеренно не содержит ни цены, ни метрик по бумаге: клиент без квалификации не должен
узнавать параметры инструмента из отказа.
"""

from __future__ import annotations

from typing import Any

STATUS_BY_CODE = {
    "INVALID_REQUEST": 422,
    "UNSUPPORTED_INSTRUMENT_CLASS": 422,
    "INSTRUMENT_NOT_FOUND": 404,
    "ACCOUNT_NOT_FOUND": 404,
    "QUALIFICATION_RESTRICTED": 403,
    "PRICE_OUT_OF_BOUNDS": 422,
    "ORDER_REJECTED": 409,
    "MCP_TIMEOUT": 504,
    "MCP_UNAVAILABLE": 503,
    "INTERNAL": 500,
}


class ApiError(Exception):
    code = "INTERNAL"

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    @property
    def status(self) -> int:
        return STATUS_BY_CODE[self.code]

    def envelope(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class ValidationFailed(ApiError):
    code = "INVALID_REQUEST"


class UnsupportedClass(ApiError):
    code = "UNSUPPORTED_INSTRUMENT_CLASS"


class InstrumentMissing(ApiError):
    code = "INSTRUMENT_NOT_FOUND"


class AccountMissing(ApiError):
    code = "ACCOUNT_NOT_FOUND"


class QualificationRestricted(ApiError):
    code = "QUALIFICATION_RESTRICTED"

    def __init__(self) -> None:
        super().__init__("Квалификация клиента не допускает сделки с этим классом инструментов.")


class McpTimedOut(ApiError):
    code = "MCP_TIMEOUT"


class McpDown(ApiError):
    code = "MCP_UNAVAILABLE"


class PriceOutOfBounds(ApiError):
    code = "PRICE_OUT_OF_BOUNDS"


class OrderRejected(ApiError):
    code = "ORDER_REJECTED"


class InternalFailure(ApiError):
    code = "INTERNAL"
