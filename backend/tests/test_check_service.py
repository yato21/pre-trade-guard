"""C-021: бюджет проверки и деградация подготовки."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Mapping

import pytest

from app.api.schemas import CheckRequest
from app.mcp.client import ToolResult
from app.service.check_service import CheckService
from app.service.errors import McpTimedOut
from test_api import FakeClient, handlers, request_body


class SlowClient(FakeClient):
    """Клиент с задержкой на каждом вызове: имитирует медленный источник для проверки бюджета."""

    def __init__(self, delay: float, slow_tools: frozenset[str] | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.delay = delay
        self.slow_tools = slow_tools

    async def call_tool(
        self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None
    ) -> ToolResult:
        if self.slow_tools is None or name in self.slow_tools:
            await asyncio.sleep(self.delay)
        return await super().call_tool(name, arguments, ttl_seconds)


def service(client: FakeClient, **kwargs: Any) -> CheckService:
    return CheckService(client=client, clock=lambda: 0.0, **kwargs)


async def test_slow_source_does_not_exceed_the_total_budget() -> None:
    """Медленный источник: проверка завершается таймаутом, а не ожиданием десятков секунд."""
    client = SlowClient(delay=0.5, handlers=handlers())
    started = time.perf_counter()
    with pytest.raises(McpTimedOut):
        await service(client, total_timeout_seconds=0.4).check(
            CheckRequest.model_validate(request_body())
        )
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0, f"общий бюджет не соблюдён: {elapsed:.2f} с"


async def test_slow_profile_degrades_instead_of_failing() -> None:
    """Профиль не успел — проверка идёт дальше с пометкой, а не отказом."""
    client = SlowClient(delay=0.5, slow_tools=frozenset({"invest_get_user_info"}), handlers=handlers())
    response = await service(
        client, total_timeout_seconds=5.0, prepare_timeout_seconds=0.1
    ).check(CheckRequest.model_validate(request_body()))

    assert response.contract_version == 1
    assert any("Профиль счёта не получен" in warning for warning in response.warnings)
    assert len(response.flags) == 5, "проверка собрана, несмотря на подготовку"


async def test_fast_profile_does_not_warn() -> None:
    """Обычный случай: предупреждения о профиле нет."""
    client = FakeClient(handlers())
    response = await service(client).check(CheckRequest.model_validate(request_body()))

    assert not any("Профиль счёта не получен" in warning for warning in response.warnings)


async def test_unknown_profile_marks_eligibility_as_estimated() -> None:
    """Непроверенная квалификация видна в флаге допуска: признак оценки и текст, а не молчание."""
    client = SlowClient(delay=0.5, slow_tools=frozenset({"invest_get_user_info"}), handlers=handlers())
    response = await service(
        client, total_timeout_seconds=5.0, prepare_timeout_seconds=0.1
    ).check(CheckRequest.model_validate(request_body()))

    eligibility = next(flag for flag in response.flags if flag.id == "eligibility")

    assert eligibility.estimated is True
    assert "квалификация не проверена" in eligibility.message
