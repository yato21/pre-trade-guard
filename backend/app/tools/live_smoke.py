# START_MODULE_CONTRACT
#   PURPOSE: Прогнать пять заявок SBER (лимит и маркет в обе стороны) и проверить ответы на дефекты.
#   SCOPE: Живой прогон и офлайн-прогон на фикстурах, проверка NaN, sources и объяснения деградаций.
#   DEPENDS: M-CHECK-SERVICE
#   LINKS: M-CHECK-API, M-ORDER-SEND, V-M-ORDER-SEND
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   DEFAULT_FIXTURES - каталог записанных ответов MCP
#   DEFAULT_OUTPUT - артефакт прогона по умолчанию
#   FixtureClient - клиент на записанных ответах
#   SMOKE_ORDERS - пять заявок SBER для прогона
#   check_response - проверки NaN, источников и warnings
#   run - живой или фикстурный прогон пяти заявок
#   main - CLI с записью артефакта
# END_MODULE_MAP
"""Живой смоук.

Проверяет не торговую логику, а целостность ответа: нет NaN, есть источники у каждого флага,
деградации объяснены в warnings. Пять заявок идут через настоящий HTTP-слой приложения.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from httpx import ASGITransport, AsyncClient

from app.config import BACKEND_ROOT, REPO_ROOT, Settings
from app.main import create_app
from app.mcp.client import MCPClient, ToolResult
from app.service.check_service import CheckService

DEFAULT_FIXTURES = BACKEND_ROOT / "tests" / "fixtures"
DEFAULT_OUTPUT = BACKEND_ROOT / "artifacts" / "live-sber-c001.json"

SMOKE_ORDERS: tuple[tuple[str, dict[str, Any]], ...] = (
    (
        "limit-buy",
        {
            "accountId": "acc-1",
            "instrument": {"ticker": "SBER", "classCode": "TQBR"},
            "direction": "buy",
            "quantity": 10,
            "orderType": "limit",
            "price": "300.10",
            "depth": 50,
            "horizonMinutes": 5,
        },
    ),
    (
        "limit-sell",
        {
            "accountId": "acc-1",
            "instrument": {"ticker": "SBER", "classCode": "TQBR"},
            "direction": "sell",
            "quantity": 10,
            "orderType": "limit",
            "price": "300.00",
            "depth": 50,
            "horizonMinutes": 5,
        },
    ),
    (
        "market-buy",
        {
            "accountId": "acc-1",
            "instrument": {"ticker": "SBER", "classCode": "TQBR"},
            "direction": "buy",
            "quantity": 20,
            "orderType": "market",
            "depth": 50,
            "horizonMinutes": 5,
        },
    ),
    (
        "market-sell",
        {
            "accountId": "acc-1",
            "instrument": {"ticker": "SBER", "classCode": "TQBR"},
            "direction": "sell",
            "quantity": 20,
            "orderType": "market",
            "depth": 50,
            "horizonMinutes": 5,
        },
    ),
    (
        "bestprice-buy",
        {
            "accountId": "acc-1",
            "instrument": {"ticker": "SBER", "classCode": "TQBR"},
            "direction": "buy",
            "quantity": 5,
            "orderType": "bestprice",
            "depth": 50,
            "horizonMinutes": 5,
        },
    ),
)


class FixtureClient:
    def __init__(self, payloads: Mapping[str, Any]) -> None:
        self.payloads = payloads

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None) -> ToolResult:
        payload = self.payloads.get(name, {})
        if name == "invest_get_candles":
            payload = payload.get(dict(arguments or {}).get("interval"), {})
        return ToolResult(tool=name, data=payload, cached=False, at="2026-11-17T09:30:00+00:00")


def _walk_numbers(value: Any) -> list[float]:
    if isinstance(value, dict):
        result: list[float] = []
        for item in value.values():
            result.extend(_walk_numbers(item))
        return result
    if isinstance(value, list):
        result = []
        for item in value:
            result.extend(_walk_numbers(item))
        return result
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return [float(value)]
    return []


def check_response(name: str, payload: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if any(math.isnan(number) or math.isinf(number) for number in _walk_numbers(payload)):
        problems.append(f"{name}: в ответе NaN или бесконечность")
    if not payload.get("sources"):
        problems.append(f"{name}: пустой sources")
    flags = payload.get("flags", [])
    if len(flags) != 5:
        problems.append(f"{name}: флагов {len(flags)} вместо пяти")
    if any(not flag.get("sources") for flag in flags):
        problems.append(f"{name}: у флага нет источников")
    if payload.get("alternative") is None and not any(
        "Альтернатива" in warning or "свеч" in warning for warning in payload.get("warnings", [])
    ):
        problems.append(f"{name}: альтернативы нет без объяснения в warnings")
    return problems


async def run(orders: int, fixtures: Path | None) -> int:
    app = create_app()
    transport = ASGITransport(app=app)
    rows: list[dict[str, Any]] = []
    problems: list[str] = []

    live_client: MCPClient | None = None
    if fixtures is None:
        live_client = MCPClient(Settings.from_env(env_file=REPO_ROOT / ".env"))
        accounts = await live_client.call_tool("invest_list_accounts", {})
        ids = [item.get("id") for item in (accounts.data.get("accounts") or []) if item.get("id")]
        if not ids:
            raise SystemExit("В песочнице нет открытых счетов: нечего проверять")
        account_id = str(ids[0])
        app.state.check_service = CheckService(client=live_client, today=date.today())
    else:
        manifest = json.loads((fixtures / "manifest.json").read_text(encoding="utf-8"))
        # Счёт берём из самой фикстуры: в офлайне живого списка счетов нет, а без него
        # первый же запрос падал с UnboundLocalError (найдено аудитом чистки).
        account_id = str(manifest["cases"][0]["request"]["accountId"])
        payloads = json.loads((fixtures / "mcp" / f"{manifest['cases'][0]['name']}.json").read_text(encoding="utf-8"))
        app.state.check_service = CheckService(
            client=FixtureClient(payloads), today=date(2026, 11, 17), clock=lambda: 0.0
        )

    try:
        async with AsyncClient(transport=transport, base_url="http://smoke") as http_client:
            for name, body in SMOKE_ORDERS[:orders]:
                response = await http_client.post("/check", json={**body, "accountId": account_id})
                payload = response.json()
                rows.append(
                    {
                        "name": name,
                        "status": response.status_code,
                        "code": payload.get("error", {}).get("code"),
                        "warnings": payload.get("warnings", []),
                    }
                )
                if response.status_code == 200:
                    problems.extend(check_response(name, payload))
    finally:
        if live_client is not None:
            await live_client.close()

    return 0 if not problems else 1, rows, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--orders", type=int, default=len(SMOKE_ORDERS))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--fixtures", type=Path, default=None, help="прогон на записанных ответах")
    args = parser.parse_args(argv)

    code, rows, problems = asyncio.run(run(args.orders, args.fixtures))
    payload = {
        "mode": "fixtures" if args.fixtures else "live",
        "rows": rows,
        "problems": problems,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for row in rows:
        print(f"{row['name']}: {row['status']} {row['code'] or ''}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
