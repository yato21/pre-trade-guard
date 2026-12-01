"""C-034 T-001: края формы ответа — мёртвый статус и сравнение неисполненной заявки.

Эти проверки — гейт приёмки, а не описание текущего поведения: на коде C-032 они падают.
`status = none` объявлен, но расчёт его не отдаёт (`full`/`partial`/`queued` покрывают все
исходы), а `deltaVsAsIsBps` при `filledLots = 0` сравнивает альтернативу с неисполненной
заявкой и врёт про «дешевле». Пока T-001 не выполнен, падение здесь ожидаемо.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from app.api.schemas import AsIsExecution, CheckRequest
from fakes.mcp import FakeClient, handlers, request_payload
from test_service import make_service

CONTRACT = Path(__file__).resolve().parents[1] / "contract" / "check.schema.json"


def test_contract_status_enum_has_no_dead_value() -> None:
    """В контракте нет статуса, который расчёт никогда не отдаёт."""
    schema = json.loads(CONTRACT.read_text(encoding="utf-8"))
    status = schema["$defs"]["AsIsExecution"]["properties"]["status"]

    assert status["enum"] == ["full", "partial", "queued"]


def test_model_rejects_dead_status() -> None:
    """Модель не принимает `none`: мёртвое значение нельзя случайно вернуть."""
    allowed = set(get_args(AsIsExecution.model_fields["status"].annotation))
    assert allowed == {"full", "partial", "queued"}

    with pytest.raises(ValidationError):
        AsIsExecution.model_validate(
            {
                "vwap": "250.10",
                "slippageBps": 0,
                "worstPrice": "250.10",
                "filledLots": 0,
                "coverage": 0,
                "impactExtraBps": 0,
                "impactExtraRangeBps": [0, 0],
                "estimated": False,
                "status": "none",
                "remainingLots": 0,
            }
        )


async def test_zero_fill_does_not_compare_with_alternative() -> None:
    """Лимит вне рынка не исполнен: «альтернатива дешевле» — ложное сообщение."""
    payload = request_payload(price="300.00")
    response = await make_service(FakeClient(handlers())).check(
        CheckRequest.model_validate(payload)
    )
    body = response.model_dump(by_alias=True, mode="json")
    as_is = body["execution"]["asIs"]

    assert as_is["filledLots"] == 0
    # Альтернатива остаётся (цена, очередь, вероятность), но сравнения с ней нет.
    assert body["alternative"] is not None
    assert body["alternative"]["deltaVsAsIsBps"] is None
