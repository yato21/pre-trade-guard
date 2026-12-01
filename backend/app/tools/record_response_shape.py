"""Записать живые ответы проверки как эталон для C-032.

Запускать в торговую сессию: вне её стакан пуст и проверка отвечает отказом. Скрипт делает
запросы по четырём классам бумаг и двум типам заявок, складывает ответы в
`backend/artifacts/response-shape-c032.json`. Тест `test_response_shape.py` сверяет сумму
заявки и остаток с числами этого артефакта — эталон пересчитывается из самого ответа.

    python3 -m app.tools.record_response_shape
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from app.api.schemas import CheckRequest
from app.config import REPO_ROOT, Settings
from app.mcp.client import MCPClient
from app.service.check_service import CheckService

ARTIFACT = REPO_ROOT / "backend" / "artifacts" / "response-shape-c032.json"
PAPERS = (
    ("SBER", "TQBR"),
    ("TMOS@", "SPBRU"),
    ("SU26238RMFS4", "TQOB"),
    ("RU000A109X37", "TQCB"),
)
ORDER_TYPES = ("limit", "market")


async def main() -> None:
    settings = Settings.from_env(env_file=REPO_ROOT / ".env")
    client = MCPClient(settings)
    await client.start()
    try:
        accounts = await client.call_tool("invest_list_accounts", {})
        account_id = (accounts.data.get("accounts") or [{}])[0].get("id")
        service = CheckService(client=client)
        responses: list[dict] = []
        for ticker, class_code in PAPERS:
            for order_type in ORDER_TYPES:
                payload: dict = {
                    "accountId": account_id,
                    "instrument": {"ticker": ticker, "classCode": class_code},
                    "direction": "buy",
                    "quantity": 1,
                    "orderType": order_type,
                    "depth": 50,
                    "horizonMinutes": 5,
                }
                if order_type == "limit":
                    payload["price"] = "0.01"  # заведомо вне рынка: цена валидна, заявка не исполнится
                label = f"{ticker}/{class_code} {order_type}"
                try:
                    response = await service.check(CheckRequest.model_validate(payload))
                except Exception as error:  # noqa: BLE001 - артефакт должен фиксировать и отказы
                    responses.append(
                        {"label": label, "request": payload, "error": f"{type(error).__name__}: {error}"}
                    )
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
        print(f"записано ответов: {ok} из {len(responses)}")
        print(f"артефакт: {ARTIFACT}")
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
