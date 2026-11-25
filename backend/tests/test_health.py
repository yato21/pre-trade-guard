"""T-001: каркас приложения отвечает на /health без сети и без токена."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import ConfigError, Settings
from app.main import create_app


@pytest.fixture
async def client() -> AsyncClient:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


async def test_health_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0"}


async def test_health_sets_latency_header(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert "X-Latency-Ms" in response.headers
    assert float(response.headers["X-Latency-Ms"]) >= 0.0


def test_settings_require_token() -> None:
    with pytest.raises(ConfigError, match="SANDBOX_TOKEN"):
        Settings.from_env(env={})


def test_settings_repr_hides_token() -> None:
    settings = Settings.from_env(env={"SANDBOX_TOKEN": "super-secret", "TINVEST_MCP_TIMEOUT": "5"})

    assert "super-secret" not in repr(settings)
    assert settings.timeout_seconds == 5.0
    assert settings.base_url.startswith("https://sandbox-invest-public-api")


def test_settings_read_env_file_without_overriding_environment(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("SANDBOX_TOKEN", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text('SANDBOX_TOKEN=from-file\nTINVEST_MCP_TIMEOUT="7.5"\n# комментарий\n', encoding="utf-8")

    settings = Settings.from_env({}, env_file=env_file)
    overridden = Settings.from_env({"SANDBOX_TOKEN": "from-env"}, env_file=env_file)

    assert settings.token == "from-file"
    assert settings.timeout_seconds == 7.5
    assert overridden.token == "from-env"


def test_create_app_exports_env_file_without_override(tmp_path: Path) -> None:
    """Значения .env попадают в os.environ, но не перекрывают уже экспортированные."""
    original_url = os.environ.get("LLM_BASE_URL")
    original_model = os.environ.get("LLM_MODEL")
    try:
        os.environ.pop("LLM_BASE_URL", None)
        os.environ.pop("LLM_MODEL", None)
        env_file = tmp_path / ".env"
        env_file.write_text(
            "LLM_BASE_URL=http://from-file\nLLM_MODEL=file-model\n", encoding="utf-8"
        )

        create_app(env_file=env_file)

        assert os.environ["LLM_BASE_URL"] == "http://from-file"
        assert os.environ["LLM_MODEL"] == "file-model"

        os.environ["LLM_MODEL"] = "from-env"
        create_app(env_file=env_file)

        assert os.environ["LLM_MODEL"] == "from-env"
    finally:
        for key, original in (("LLM_BASE_URL", original_url), ("LLM_MODEL", original_model)):
            if original is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = original
