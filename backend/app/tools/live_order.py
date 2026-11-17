# START_MODULE_CONTRACT
#   PURPOSE: Живой прогон отправки лимитной заявки RNFT в песочницу через POST /orders.
#   SCOPE: Выбор счёта, проверка и отправка одного лота, сверка с invest_get_orders, запись артефакта.
#   DEPENDS: M-ORDER-SEND, M-CHECK-API
#   LINKS: M-LIVE-ORDER, V-M-ORDER-SEND
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   TICKER - бумага живого прогона
#   CLASS_CODE - класс бумаги
#   DEFAULT_OUTPUT - путь артефакта по умолчанию
#   BACKEND_ROOT - корень бэкенда для путей
#   build_artifact - собрать артефакт живой заявки без секретов
#   run - прогон через ASGI и запись результата
#   main - CLI с ключом идемпотентности и путём артефакта
# END_MODULE_MAP
"""Живой прогон отправки заявки.

Проверяет не расчёт, а путь «карточка → заявка → брокер»: /check строит числа, /orders отправляет
 ровно тот же объём и цену, invest_get_orders подтверждает, что заявка видна в песочнице.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from httpx import ASGITransport, AsyncClient

from app.config import REPO_ROOT, Settings
from app.main import create_app
from app.mcp.client import MCPClient
from app.orders.send import OrderSender
from app.service.check_service import CheckService

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = BACKEND_ROOT / "artifacts" / "live-order-c002.json"
TICKER = "RNFT"
CLASS_CODE = "TQBR"


def build_artifact(
    *,
    check: Mapping[str, Any] | None,
    order: Mapping[str, Any] | None,
    broker_orders: list[str],
    key: str,
    account_id: str,
    problems: list[str],
) -> dict[str, Any]:
    return {
        "mode": "live",
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "accountTail": account_id[-4:] if account_id else "",
        "idempotencyKey": key,
        "instrument": f"{TICKER}_{CLASS_CODE}",
        "check": {
            "slippageBps": (check or {}).get("execution", {}).get("asIs", {}).get("slippageBps"),
            "totalBps": (check or {}).get("execution", {}).get("is", {}).get("totalBps"),
            "flags": [flag.get("severity") for flag in (check or {}).get("flags", [])],
            "snapshotAt": (check or {}).get("snapshotAt"),
        },
        "order": {
            "orderId": (order or {}).get("orderId"),
            "status": (order or {}).get("status"),
            "quantity": (order or {}).get("quantity"),
            "price": (order or {}).get("price"),
            "executedLots": (order or {}).get("executedLots"),
            "executedPrice": (order or {}).get("executedPrice"),
        },
        "brokerOrders": broker_orders,
        "brokerOrderCount": len(broker_orders),
        "problems": problems,
    }


async def run(key: str | None, output: Path) -> int:
    app = create_app()
    transport = ASGITransport(app=app)
    problems: list[str] = []
    client = MCPClient(Settings.from_env(env_file=REPO_ROOT / ".env"))
    account_id = ""
    check_payload: Mapping[str, Any] | None = None
    order_payload: Mapping[str, Any] | None = None
    broker_orders: list[str] = []
    idempotency_key = key or str(uuid.uuid4())

    try:
        accounts = await client.call_tool("invest_list_accounts", {})
        ids = [item.get("id") for item in (accounts.data.get("accounts") or []) if item.get("id")]
        if not ids:
            raise SystemExit("В песочнице нет открытых счетов: нечего отправлять")
        account_id = str(ids[0])
        service = CheckService(client=client)
        app.state.check_service = service
        app.state.order_sender = OrderSender(service, store_path=BACKEND_ROOT / "artifacts" / "orders-idempotency.json")

        book = await client.call_tool("invest_get_orderbook", {"instrumentId": f"{TICKER}_{CLASS_CODE}", "depth": 1})
        bids = book.data.get("bids") or []
        if not bids:
            raise SystemExit("Стакан пуст: цену для лимитной заявки не выбрать")
        price = str(bids[0]["price"]["value"])

        async with AsyncClient(transport=transport, base_url="http://live-order") as http_client:
            check_response = await http_client.post(
                "/check",
                json={
                    "accountId": account_id,
                    "instrument": {"ticker": TICKER, "classCode": CLASS_CODE},
                    "direction": "buy",
                    "quantity": 1,
                    "orderType": "limit",
                    "price": price,
                    "depth": 50,
                    "horizonMinutes": 5,
                },
            )
            check_payload = check_response.json()
            if check_response.status_code != 200:
                problems.append(f"/check ответил {check_response.status_code}")

            order_response = await http_client.post(
                "/orders",
                json={
                    "accountId": account_id,
                    "instrument": {"ticker": TICKER, "classCode": CLASS_CODE},
                    "direction": "buy",
                    "quantity": 1,
                    "orderType": "limit",
                    "price": price,
                    "idempotencyKey": idempotency_key,
                },
            )
            order_payload = order_response.json()
            if order_response.status_code != 200:
                problems.append(f"/orders ответил {order_response.status_code}: {order_payload.get('error', {}).get('code')}")

        orders = await client.call_tool("invest_get_orders", {"accountId": account_id, "responseView": ["BASE"]})
        broker_orders = [
            str(item.get("orderId"))
            for item in (orders.data.get("orders") or [])
            if item.get("orderId")
        ]
        order_id = (order_payload or {}).get("orderId")
        if order_id and order_id not in broker_orders:
            problems.append("Заявка не найдена в invest_get_orders")
        if not order_id:
            problems.append("Ответ /orders не содержит orderId")
    finally:
        await client.close()

    artifact = build_artifact(
        check=check_payload,
        order=order_payload,
        broker_orders=broker_orders,
        key=idempotency_key,
        account_id=account_id,
        problems=problems,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"live: orderId {artifact['order']['orderId']}, статус {artifact['order']['status']}, "
        f"проблем {len(problems)}, записано {output}",
        file=sys.stderr,
    )
    return 0 if not problems else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--idempotency-key", default=None)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    return asyncio.run(run(args.idempotency_key, args.output))


if __name__ == "__main__":
    raise SystemExit(main())
