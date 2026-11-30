# START_MODULE_CONTRACT
#   PURPOSE: Наполнить избранное песочницы бумагами всех анализируемых классов, чтобы экран заявки
#            показывал готовый список до поиска.
#   SCOPE: Список бумаг по классам, поиск uid через invest_find_instrument, группа избранного,
#           добавление через invest_edit_favorite_instruments и проверка результата.
#           Эталонных чисел не пишет и проверку заявки не трогает.
#   DEPENDS: M-MCP-CLIENT, M-CONFIG
#   LINKS: M-MCP-CLIENT, V-M-MCP-CLIENT
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   GROUP_NAME - имя группы избранного для демонстрационного набора
#   GROUP_COLOR - цвет группы в HEX
#   SEED - бумаги по классам: голубые фишки, неликвидная акция, фонд и облигации
#   find_uid - найти uid бумаги по тикеру и режиму торгов
#   ensure_group - создать группу избранного, если её ещё нет
#   seed - добавить бумаги в избранное и вернуть фактический список
#   main - наполнить избранное и напечатать результат
# END_MODULE_MAP
"""Наполнение избранного песочницы.

Запускается вручную с токеном песочницы; в pytest-гейт не входит, потому что меняет состояние
аккаунта. Повторный запуск безопасен: бумаги добавляются идемпотентно, группа переиспользуется.

Валюту, фьючерсы и опционы не добавляем: проверка заявки их не анализирует (ALLOWED_KINDS).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from app.config import REPO_ROOT, Settings
from app.mcp.client import MCPClient

try:  # пакетный запуск и запуск файлом — оба должны работать
    from app.instruments.service import ALLOWED_KINDS
except ImportError:  # pragma: no cover - защита от запуска вне пакета
    ALLOWED_KINDS = ("share", "etf", "bond")

# Имя группы: по нему находим существующую группу, чтобы не плодить дубли.
GROUP_NAME = "Демо"  # noqa: S105 - имя группы, не секрет
GROUP_COLOR = "2F6FED"

# Список по классам: голубые фишки, неликвидная акция (широкий спред, тонкий стакан), фонд,
# облигации — ликвидная ОФЗ и корпоративная. Режим торгов важен: для TICKER он обязателен.
SEED: tuple[tuple[str, str, str], ...] = (
    ("share", "SBER", "TQBR"),
    ("share", "GAZP", "TQBR"),
    ("share", "LKOH", "TQBR"),
    ("share", "RNFT", "TQBR"),  # неликвид: тонкий стакан и широкий спред
    ("etf", "TMOS@", "SPBRU"),  # брокер отдаёт ETF с «@» в тикере и режимом SPBRU
    ("bond", "SU26238RMFS4", "TQOB"),  # ОФЗ
    ("bond", "RU000A109X37", "TQCB"),  # корпоративная, менее ликвидна, чем ОФЗ
)


# START_CONTRACT: find_uid
#   PURPOSE: Найти uid бумаги по тикеру и режиму торгов через поиск сервиса инструментов.
#            `STATIC_DATA` обязателен: без него ответ не содержит `instrumentKind`, и класс
#            не отличить от облигации с похожим тикером.
#   INPUTS: { client: MCPClient - клиент, ticker: str, class_code: str, kind: str - ожидаемый класс }
#   OUTPUTS: { str - uid бумаги; ошибка, если бумага не найдена или класс не совпал }
#   SIDE_EFFECTS: [сетевой вызов MCP]
# END_CONTRACT: find_uid
async def find_uid(client: MCPClient, ticker: str, class_code: str, kind: str) -> str:
    result = await client.call_tool(
        "invest_find_instrument",
        {"query": ticker, "apiTradeAvailableFlag": True, "responseView": ["BASE", "IDENTIFIERS", "STATIC_DATA"]},
    )
    rows = result.data.get("instruments") or result.data.get("data") or []
    wanted = {"share": "INSTRUMENT_TYPE_SHARE", "etf": "INSTRUMENT_TYPE_ETF", "bond": "INSTRUMENT_TYPE_BOND"}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("ticker") or "").strip().upper() != ticker.upper():
            continue
        if str(row.get("classCode") or "").strip().upper() != class_code.upper():
            continue
        actual = str(row.get("instrumentKind") or "")
        if wanted.get(kind) and actual != wanted[kind]:
            continue
        uid = str(row.get("uid") or row.get("instrumentUid") or "").strip()
        if uid:
            return uid
    raise SystemExit(f"не найдена бумага {ticker} ({class_code}, {kind})")


# START_CONTRACT: ensure_group
#   PURPOSE: Вернуть id демонстрационной группы избранного, создав её при первом запуске.
#   INPUTS: { client: MCPClient - клиент }
#   OUTPUTS: { str | None - id группы; None, если группы не поддерживаются }
#   SIDE_EFFECTS: [сетевой вызов MCP, создание группы]
# END_CONTRACT: ensure_group
async def ensure_group(client: MCPClient) -> str | None:
    groups = await client.call_tool("invest_get_favorite_groups", {})
    for group in (groups.data.get("groups") or []):
        if isinstance(group, dict) and str(group.get("groupName") or "") == GROUP_NAME:
            return str(group.get("groupId") or "") or None
    created = await client.call_tool(
        "invest_create_favorite_group",
        {"groupName": GROUP_NAME, "groupColor": GROUP_COLOR},
    )
    return str(created.data.get("groupId") or "") or None


# START_CONTRACT: seed
#   PURPOSE: Добавить бумаги всех анализируемых классов в избранное и вернуть фактический список.
#   INPUTS: { client: MCPClient - клиент }
#   OUTPUTS: { list[dict] - избранные бумаги из ответа сервиса }
#   SIDE_EFFECTS: [сетевые вызовы MCP, изменение избранного аккаунта]
# END_CONTRACT: seed
async def seed(client: MCPClient) -> list[dict[str, Any]]:
    group_id = await ensure_group(client)
    instruments: list[dict[str, Any]] = []
    for kind, ticker, class_code in SEED:
        if kind not in ALLOWED_KINDS:
            raise SystemExit(f"класс {kind} не анализируется проверкой заявки")
        uid = await find_uid(client, ticker, class_code, kind)
        instruments.append({"instrumentId": uid})
        print(f"  {kind:<5} {ticker:<15} {uid}")
    arguments: dict[str, Any] = {
        "instruments": instruments,
        "actionType": "EDIT_FAVORITES_ACTION_TYPE_ADD",
    }
    if group_id:
        arguments["groupId"] = group_id
    updated = await client.call_tool("invest_edit_favorite_instruments", arguments)
    return list(updated.data.get("favoriteInstruments") or [])


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Наполнить избранное песочницы бумагами всех классов.")
    parser.add_argument("--dry-run", action="store_true", help="Только найти uid, ничего не добавлять")
    args = parser.parse_args(argv)

    settings = Settings.from_env(env_file=REPO_ROOT / ".env")
    client = MCPClient(settings)
    await client.start()
    try:
        if args.dry_run:
            for kind, ticker, class_code in SEED:
                uid = await find_uid(client, ticker, class_code, kind)
                print(f"  {kind:<5} {ticker:<15} {uid}")
            return 0
        print(f"Группа «{GROUP_NAME}»:")
        items = await seed(client)
    finally:
        await client.close()

    print(f"\nВ избранном ({len(items)}):")
    for item in items:
        print(f"  {item.get('ticker'):<15} {item.get('instrumentKind', ''):<25} {item.get('name', '')}")
    return 0 if items else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))