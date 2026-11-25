# START_MODULE_CONTRACT
#   PURPOSE: Замерить латентность /check: 25 последовательных запросов, p50 и p95, артефакт и код возврата.
#   SCOPE: Живой прогон через ASGI с MCP-клиентом и офлайн-прогон на записанных фикстурах.
#           Расчёты — в M-CHECK-SERVICE.
#   DEPENDS: M-CHECK-SERVICE, M-MCP-CLIENT
#   LINKS: M-LATENCY-BENCH, V-M-LATENCY-BENCH
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   BACKEND_ROOT - каталог backend
#   DEFAULT_FIXTURES - каталог записанных ответов MCP
#   DEFAULT_OUTPUT - артефакт замера по умолчанию
#   P95_LIMIT_MS - порог p95 из спеки
#   FixtureClient - клиент на записанных ответах
#   percentile - перцентиль по отсортированному ряду
#   fixture_cases - разобрать манифест фикстур
#   run_fixture_mode - прогон на записанных ответах MCP
#   run_live_mode - прогон с живым MCP
#   main - CLI с порогом p95 и кодом возврата
# END_MODULE_MAP
"""Замер латентности.

Порог спеки — p95 не больше 1500 мс. Код возврата 1 при превышении, чтобы это можно было
использовать как гейт в CI после подключения токена.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from httpx import ASGITransport, AsyncClient

from app.api.schemas import CheckRequest
from app.config import REPO_ROOT, Settings
from app.main import create_app
from app.mcp.client import MCPClient, ToolResult
from app.service.check_service import CheckService

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURES = BACKEND_ROOT / "tests" / "fixtures"
DEFAULT_OUTPUT = BACKEND_ROOT / "artifacts" / "latency-c001.json"
P95_LIMIT_MS = 1500


class FixtureClient:
    def __init__(self, payloads: Mapping[str, Any]) -> None:
        self.payloads = payloads

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None) -> ToolResult:
        payload = self.payloads.get(name, {})
        if name == "invest_get_candles":
            payload = payload.get(dict(arguments or {}).get("interval"), {})
        return ToolResult(tool=name, data=payload, cached=False, at="2026-11-17T09:30:00+00:00")


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return ordered[index]


def fixture_cases(fixtures: Path) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    manifest = json.loads((fixtures / "manifest.json").read_text(encoding="utf-8"))
    cases = []
    for case in manifest["cases"]:
        name = case["name"]
        payloads = json.loads((fixtures / "mcp" / f"{name}.json").read_text(encoding="utf-8"))
        cases.append((case["request"], payloads))
    return cases


async def run_fixture_mode(requests: int, fixtures: Path) -> tuple[list[int], list[str]]:
    app = create_app()
    transport = ASGITransport(app=app)
    cases = fixture_cases(fixtures)
    latencies: list[int] = []
    statuses: list[str] = []
    async with AsyncClient(transport=transport, base_url="http://bench") as http_client:
        for index in range(requests):
            body, payloads = cases[index % len(cases)]
            app.state.check_service = CheckService(
                client=FixtureClient(payloads), today=date(2026, 11, 17), clock=time.perf_counter
            )
            started = time.perf_counter()
            response = await http_client.post("/check", json=body)
            latencies.append(int((time.perf_counter() - started) * 1000))
            statuses.append(str(response.status_code))
    return latencies, statuses


async def run_live_mode(requests: int) -> tuple[list[int], list[str]]:
    settings = Settings.from_env(env_file=REPO_ROOT / ".env")
    app = create_app()
    transport = ASGITransport(app=app)
    latencies: list[int] = []
    statuses: list[str] = []
    fixtures_cases = fixture_cases(DEFAULT_FIXTURES)
    bodies = [body for body, _ in fixtures_cases]
    async with MCPClient(settings) as client:
        accounts = await client.call_tool("invest_list_accounts", {})
        ids = [item.get("id") for item in (accounts.data.get("accounts") or []) if item.get("id")]
        if not ids:
            raise SystemExit("В песочнице нет открытых счетов: нечего замерять")
        account_id = str(ids[0])
        app.state.check_service = CheckService(client=client)
        async with AsyncClient(transport=transport, base_url="http://bench") as http_client:
            for index in range(requests):
                started = time.perf_counter()
                response = await http_client.post(
                    "/check", json={**bodies[index % len(bodies)], "accountId": account_id}
                )
                latencies.append(int((time.perf_counter() - started) * 1000))
                statuses.append(str(response.status_code))
    return latencies, statuses


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=25)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--fixtures-mode", action="store_true", help="прогон на записанных ответах вместо живого MCP")
    args = parser.parse_args(argv)

    if args.fixtures_mode:
        latencies, statuses = asyncio.run(run_fixture_mode(args.requests, args.fixtures))
        mode = "fixtures"
    else:
        latencies, statuses = asyncio.run(run_live_mode(args.requests))
        mode = "live"

    p50 = percentile(latencies, 0.50)
    p95 = percentile(latencies, 0.95)
    payload = {
        "mode": mode,
        "requests": len(latencies),
        "p50Ms": p50,
        "p95Ms": p95,
        "maxMs": max(latencies),
        "minMs": min(latencies),
        "medianMs": int(statistics.median(latencies)),
        "statuses": statuses,
        "latenciesMs": latencies,
        "p95LimitMs": P95_LIMIT_MS,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{mode}: p50 {p50} мс, p95 {p95} мс, записано {args.output}", file=sys.stderr)
    return 1 if p95 > P95_LIMIT_MS else 0


if __name__ == "__main__":
    raise SystemExit(main())
