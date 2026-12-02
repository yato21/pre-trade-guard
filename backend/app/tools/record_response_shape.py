# START_MODULE_CONTRACT
#   PURPOSE: Записать живые ответы проверки как эталон формы ответа C-032.
#   SCOPE: Песочница, четыре класса бумаг, четыре сценария (полное исполнение, глубокая заявка, лимит в очередь, лимит с пересечением).
#   DEPENDS: M-CHECK-SERVICE, M-MCP-CLIENT
#   LINKS: C-032, V-M-CHECK-SERVICE
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   main - записать ответы проверки в артефакт и упасть, если запись неполная
#   ARTIFACT - константа эталона формы ответа
#   DEEP_QUANTITY - константа эталона формы ответа
#   PAPERS - константа эталона формы ответа
# END_MODULE_MAP
"""Записать живые ответы проверки как эталон для C-032.

Запускать в торговую сессию: вне её стакан пуст и проверка отвечает отказом. Скрипт берёт
стакан каждой бумаги, строит валидные цены лимита (лучший bid — не пересекает, лучший ask —
пересекает) и записывает три сценария на бумагу: рыночную мелкую (полное исполнение),
рыночную глубокую (частичное/без исполнения) и лимит в очередь.

    python3 -m app.tools.record_response_shape

Код возврата 1, если хотя бы одна нога не записалась: артефакт не должен выглядеть полным,
когда часть ответов — отказы.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.api.schemas import CheckRequest
from app.config import REPO_ROOT, Settings
from app.mcp.client import MCPClient, MCPError
from app.service.check_service import CheckService
from app.service.errors import ApiError

ARTIFACT = REPO_ROOT / "backend" / "artifacts" / "response-shape-c032.json"
PAPERS = (
    ("SBER", "TQBR"),
    ("TMOS@", "SPBRU"),
    ("SU26238RMFS4", "TQOB"),
    ("RU000A109X37", "TQCB"),
)
DEEP_QUANTITY = 1_000_000


async def main() -> int:
    settings = Settings.from_env(env_file=REPO_ROOT / ".env")
    client = MCPClient(settings)
    await client.start()
    failures = 0
    try:
        accounts = await client.call_tool("invest_list_accounts", {})
        account_id = (accounts.data.get("accounts") or [{}])[0].get("id")
        service = CheckService(client=client)
        responses: list[dict[str, Any]] = []
        for ticker, class_code in PAPERS:
            base = {
                "accountId": account_id,
                "instrument": {"ticker": ticker, "classCode": class_code},
                "direction": "buy",
                "depth": 50,
                "horizonMinutes": 5,
            }
            # Первая проверка не требует цены: из неё же берём лучшие цены для лимитов.
            first_label = f"{ticker}/{class_code} market_full"
            try:
                first = await service.check(
                    CheckRequest.model_validate({**base, "orderType": "market", "quantity": 1})
                )
            except (MCPError, ApiError) as error:
                # Отказы пишем с запросом своего сценария, а не market-запросом под лимитной меткой:
                # иначе по артефакту не понять, что именно не получилось.
                for name, overrides in (
                    ("market_full", {"orderType": "market", "quantity": 1}),
                    ("market_deep", {"orderType": "market", "quantity": DEEP_QUANTITY}),
                    ("limit_queue", {"orderType": "limit", "quantity": 1, "price": "0"}),
                    ("limit_crossing", {"orderType": "limit", "quantity": DEEP_QUANTITY, "price": "0"}),
                ):
                    responses.append(
                        {
                            "label": f"{ticker}/{class_code} {name}",
                            "request": {**base, **overrides},
                            "error": f"{type(error).__name__}: {error}",
                        }
                    )
                failures += 4
                continue
            responses.append(
                {
                    "label": first_label,
                    "request": {**base, "orderType": "market", "quantity": 1},
                    "response": first.model_dump(by_alias=True, mode="json"),
                }
            )
            best_bid = Decimal(str(first.book.best_bid))
            best_ask = Decimal(str(first.book.best_ask))
            scenarios = (
                ("market_deep", {"orderType": "market", "quantity": DEEP_QUANTITY}),
                # Лимит по лучшему bid не пересекает стакан: остаток встаёт в очередь.
                ("limit_queue", {"orderType": "limit", "quantity": 1, "price": str(best_bid)}),
                # Лимит по лучшему ask пересекает: исполнение частичное, остаток в очереди.
                ("limit_crossing", {"orderType": "limit", "quantity": DEEP_QUANTITY, "price": str(best_ask)}),
            )
            for name, overrides in scenarios:
                payload = {**base, **overrides}
                label = f"{ticker}/{class_code} {name}"
                try:
                    response = await service.check(CheckRequest.model_validate(payload))
                except (MCPError, ApiError) as error:
                    responses.append(
                        {"label": label, "request": payload, "error": f"{type(error).__name__}: {error}"}
                    )
                    failures += 1
                    continue
                responses.append(
                    {
                        "label": label,
                        "request": payload,
                        "response": response.model_dump(by_alias=True, mode="json"),
                    }
                )
        ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
        ARTIFACT.write_text(
            json.dumps(
                {"generatedAt": datetime.now(tz=UTC).isoformat(), "responses": responses},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        ok = sum(1 for item in responses if "response" in item)
        print(f"записано ответов: {ok} из {len(responses)} (отказов: {failures})")
        print(f"артефакт: {ARTIFACT}")
        return 0 if failures == 0 else 1
    finally:
        await client.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
