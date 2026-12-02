"""T-001: каркас приложения отвечает на /health без сети и без токена."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.testclient import TestClient

from app.config import ConfigError, Settings
from app.main import create_app


@pytest.fixture
async def client() -> AsyncClient:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


def test_version_matches_pyproject() -> None:
    """Версия проекта и версия пакета не расходятся: релиз правит манифест, тест ловит расхождение."""
    import tomllib
    from pathlib import Path

    import app

    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject.open("rb") as handle:
        declared = tomllib.load(handle)["project"]["version"]

    assert declared == app.__version__


async def test_health_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.2.1"}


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


def test_lifespan_closes_mcp_client_on_shutdown() -> None:
    """Остановка приложения закрывает MCP-клиент.

    Фиксирует сохранение поведения после перехода с add_event_handler на lifespan.
    Жизненный цикл запускает TestClient, поэтому тест не опирается на внутренние
    атрибуты Starlette.
    """
    app = create_app()
    closed: list[bool] = []

    class FakeClient:
        async def close(self) -> None:
            closed.append(True)

    app.state.client = FakeClient()

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert closed == []

    assert closed == [True]
    assert app.state.client is None
