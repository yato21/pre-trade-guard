"""Сквозная корреляция запроса: заголовок X-Request-Id (и X-Check-Id для текста карточки).

Без этого браузерный шаг «проверка → текст» не склеивается с серверным логом MCP и модели:
у /check, /check/narrative и /check/investigate свои requestId, а общего идентификатора не было.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.service.check_service import CheckService
from fakes.mcp import FakeClient, handlers, request_payload


@pytest.fixture
def app_with():
    app = create_app()
    app.state.check_service = CheckService(
        client=FakeClient(handlers()),
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: uuid.UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )
    return app


async def test_request_id_is_echoed_and_written_to_every_log_line(app_with, capsys) -> None:
    """Идентификатор из заголовка возвращается и попадает в запись запроса."""
    transport = ASGITransport(app=app_with, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.post(
            "/check", json=request_payload(), headers={"X-Request-Id": "e2e-cycle-17"}
        )

    assert response.status_code == 200
    assert response.headers["X-Request-Id"] == "e2e-cycle-17"
    output = capsys.readouterr().out
    assert '"cid": "e2e-cycle-17"' in output, output


async def test_check_id_of_the_parent_check_is_logged(app_with, capsys) -> None:
    """Текст карточки несёт идентификатор проверки, к которой относится."""
    transport = ASGITransport(app=app_with, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.post(
            "/check",
            json=request_payload(),
            headers={"X-Request-Id": "narrative-17", "X-Check-Id": "check-17"},
        )

    assert response.status_code == 200
    output = capsys.readouterr().out
    assert '"checkId": "check-17"' in output, output


async def test_without_header_the_request_gets_its_own_id(app_with) -> None:
    """Внешний клиент без заголовка не остаётся без идентификатора в логе."""
    transport = ASGITransport(app=app_with, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        response = await http_client.get("/health")

    generated = response.headers["X-Request-Id"]
    assert len(generated) >= 16