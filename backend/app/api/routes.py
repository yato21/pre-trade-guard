# START_MODULE_CONTRACT
#   PURPOSE: HTTP-слой: POST /check, разбор модели запроса, маппинг ошибок и проверка ответа схемой.
#   SCOPE: Роут, обработчики исключений, проверка схемы перед отправкой. Расчёты — в M-CHECK-SERVICE.
#   DEPENDS: M-CHECK-SERVICE, M-CHECK-API
#   LINKS: M-CHECK-API, V-M-CHECK-API
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   router - маршруты API
#   check - POST /check
#   api_error_handler - ApiError в конверт ошибки с кодом и статусом
#   validation_error_handler - ValidationError в INVALID_REQUEST 422
# END_MODULE_MAP
"""HTTP-слой /check.

Ответ проверяется схемой контракта до отправки: расхождение модели и схемы — это 500 INTERNAL,
а не тихая отправка неверного тела. Ошибки MCP, инструмента и квалификации маппятся в коды спеки.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.contract_schema import ContractViolation, validate_or_raise
from app.api.schemas import CheckRequest, CheckResponse
from app.service.check_service import CheckService
from app.service.errors import ApiError, InternalFailure

router = APIRouter()


# START_CONTRACT: check
#   PURPOSE: Принять заявку, посчитать ответ сервисом и провалидировать его схемой.
#   INPUTS: { request: CheckRequest - заявка, http_request: Request - запрос с app.state }
#   OUTPUTS: { CheckResponse - ответ контракта }
#   SIDE_EFFECTS: [сетевые вызовы MCP через сервис]
# END_CONTRACT: check
@router.post("/check", response_model=CheckResponse)
async def check(request: CheckRequest, http_request: Request) -> CheckResponse:
    service: CheckService = getattr(http_request.app.state, "check_service", None)
    if service is None:
        service = CheckService(client=http_request.app.state.resolve_client())

    response = await service.check(request)

    try:
        validate_or_raise(response.model_dump(by_alias=True, mode="json"))
    except ContractViolation as error:
        raise InternalFailure(f"Ответ не соответствует схеме контракта: {error}") from error
    return response


# START_CONTRACT: api_error_handler
#   PURPOSE: Превратить ApiError в JSON-конверт с кодом, сообщением и HTTP-статусом из контракта.
#   INPUTS: { http_request: Request, error: ApiError }
#   OUTPUTS: { JSONResponse - конверт ошибки }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: api_error_handler
async def api_error_handler(http_request: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(status_code=error.status, content=error.envelope())


async def validation_error_handler(http_request: Request, error: RequestValidationError) -> JSONResponse:
    details: dict[str, Any] = {"issues": [str(item.get("msg")) for item in error.errors()]}
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "INVALID_REQUEST", "message": "Заявка не прошла валидацию.", "details": details}},
    )
