# START_MODULE_CONTRACT
#   PURPOSE: Записать ответы MCP по двадцати заявкам в fixtures/mcp для офлайн-тестов.
#   SCOPE: Обёртка клиента, журнал вызовов, запуск сервиса по заявкам из fixtures/orders и запись JSON.
#           Эталонные числа не пишутся: их считает человек.
#   DEPENDS: M-CHECK-SERVICE, M-MCP-CLIENT
#   LINKS: M-FIXTURE-RECORDER, V-M-FIXTURE-RECORDER
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   BACKEND_ROOT - каталог backend
#   DEFAULT_FIXTURES - каталог записанных ответов MCP
#   RecordingClient - клиент, запоминающий ответы по имени инструмента
#   record - записать ответы для набора заявок
#   main - обойти заявки и записать ответы MCP
# END_MODULE_MAP
"""Рекордер фикстур.

Запускается вручную с SANDBOX_TOKEN, в pytest-гейт не входит: живой рынок меняется каждую минуту.
Пишет только ответы MCP; заявки и эталон остаются в репозитории как есть.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Mapping

from app.api.schemas import CheckRequest
from app.config import REPO_ROOT, Settings
from app.mcp.client import MCPClient, ToolResult
from app.service.check_service import CheckService

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURES = BACKEND_ROOT / "tests" / "fixtures"


class RecordingClient:
    def __init__(self, inner: MCPClient) -> None:
        self.inner = inner
        self.payloads: dict[str, Any] = {}

    async def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None, ttl_seconds: float | None = None) -> ToolResult:
        result = await self.inner.call_tool(name, arguments, ttl_seconds)
        if name == "invest_get_candles":
            interval = dict(arguments or {}).get("interval", "unknown")
            self.payloads.setdefault(name, {})[interval] = result.data
        else:
            self.payloads[name] = result.data
        return result

    async def close(self) -> None:
        await self.inner.close()


async def record(fixtures: Path, only: str | None) -> int:
    orders = sorted((fixtures / "orders").glob("*.json"))
    if only:
        orders = [path for path in orders if path.stem == only]
    settings = Settings.from_env(env_file=REPO_ROOT / ".env")
    written = 0
    async with MCPClient(settings) as live:
        for path in orders:
            recorder = RecordingClient(live)
            service = CheckService(client=recorder)  # type: ignore[arg-type]
            request = CheckRequest.model_validate(json.loads(path.read_text(encoding="utf-8")))
            await service.check(request)
            target = fixtures / "mcp" / f"{path.stem}.json"
            target.write_text(json.dumps(recorder.payloads, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            written += 1
            print(f"записано {target.relative_to(BACKEND_ROOT)}", file=sys.stderr)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument("--only", default=None, help="имя одной заявки")
    args = parser.parse_args(argv)
    written = asyncio.run(record(args.fixtures, args.only))
    print(f"готово: {written} файлов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
