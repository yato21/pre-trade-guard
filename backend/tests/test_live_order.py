"""T-006: артефакт живой заявки не содержит секретов и фиксирует проблемы."""

from __future__ import annotations

from app.tools.live_order import build_artifact


def test_artifact_masks_account_and_records_problems() -> None:
    artifact = build_artifact(
        check={"execution": {"asIs": {"slippageBps": 21.3}, "is": {"totalBps": 24.5}}, "flags": [], "snapshotAt": "t"},
        order={"orderId": "ord-1", "status": "NEW", "quantity": 1, "price": "87.4"},
        broker_orders=["ord-1"],
        key="key-12345678",
        account_id="8babf739-2266-48fb-ac8e-2ade1f25035d",
        problems=[],
    )

    assert artifact["accountTail"] == "035d"
    assert artifact["idempotencyKey"] == "key-12345678"
    assert artifact["order"]["orderId"] == "ord-1"
    assert artifact["problems"] == []
    assert artifact["mode"] == "live"
    assert "8babf739" not in str(artifact)
