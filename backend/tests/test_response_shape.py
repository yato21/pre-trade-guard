"""C-032: машинночитаемые последствия заявки — сумма, статус исполнения, остаток.

Проверки не выдумывают числа: ожидаемая сумма выводится из самого ответа
(`filledLots × lotSize × vwap + is.totalRub`), статус — из `coverage`, типа заявки и
количества. Живой эталон читается из артефакта, записанного в торговую сессию.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.api.schemas import CheckRequest
from fakes.mcp import FakeClient, handlers, request_payload
from test_service import make_service

ARTIFACT = Path(__file__).resolve().parents[1] / "artifacts" / "response-shape-c032.json"


def order_value(response) -> Decimal:
    execution = response.model_dump(by_alias=True, mode="json")["execution"]
    filled = Decimal(int(execution["asIs"]["filledLots"]))
    return filled * Decimal(str(response.instrument.lot_size)) * Decimal(execution["asIs"]["vwap"])


async def check_with(payload: dict) -> object:
    client = FakeClient(handlers())
    return await make_service(client).check(CheckRequest.model_validate(payload))


def execution_of(response) -> dict:
    return response.model_dump(by_alias=True, mode="json")["execution"]


async def test_order_value_is_the_order_notional() -> None:
    """Сумма заявки — её номинал по фиксированной цене, без накрутки издержек.

    Задержка и влияние уже сидят в средней цене исполнения, а стоимость неисполненной части —
    не списание, поэтому складывать номинал с полными издержками нельзя (нашло ревью C-032).
    """
    payload = request_payload()
    response = await check_with(payload)

    execution = execution_of(response)
    expected = (
        Decimal(int(payload["quantity"])) * Decimal(str(response.instrument.lot_size)) * Decimal(payload["price"])
    )

    assert Decimal(execution["orderValueRub"]).quantize(Decimal("0.01")) == expected.quantize(Decimal("0.01"))
    assert execution["orderValueEstimated"] is False, "лимитная заявка с фиксированной ценой — не оценка"


async def test_order_value_matches_derived_narrative_number() -> None:
    """То же число, что код готовит для текста модели: в одном пайплайне не может быть двух сумм."""
    from app.llm.orchestrator import derived_numbers

    response = await check_with(request_payload())
    derived = derived_numbers(response.model_dump(by_alias=True, mode="json"))

    assert Decimal(derived["orderValueRub"]) == Decimal(execution_of(response)["orderValueRub"])



async def test_order_value_covers_partial_and_zero_fill_paths() -> None:
    """Номинал не зависит от исполнения: лимит частичный и нулевой считаются по своей цене."""
    for quantity, price in ((500, "300.15"), (100, "300.00")):
        response = await check_with(request_payload(quantity=quantity, price=price))
        execution = execution_of(response)
        expected = (
            Decimal(quantity) * Decimal(str(response.instrument.lot_size)) * Decimal(price)
        )
        assert Decimal(execution["orderValueRub"]) == expected, (quantity, price)
        assert execution["orderValueEstimated"] is False, "лимит с ценой — не оценка"


async def test_sell_order_value_is_the_notional() -> None:
    """Продажа: сумма — тот же номинал, знак сделки на сумму не влияет."""
    payload = request_payload(direction="sell", price="300.00", quantity=100)
    response = await check_with(payload)
    execution = execution_of(response)
    expected = Decimal(100) * Decimal(str(response.instrument.lot_size)) * Decimal("300.00")

    assert Decimal(execution["orderValueRub"]) == expected


def test_order_value_is_computed_from_the_price_shown_to_the_client() -> None:
    """Номинал считается от цены в записи клиента: иначе сумма расходится с ответом (живой прогон 02.12)."""
    from decimal import Decimal

    from app.api.schemas import CheckRequest
    from app.execution.book import WalkResult
    from app.service.check_service import _order_value_rub

    walk = WalkResult(
        vwap=Decimal("284.5120634448"),
        filled_lots=Decimal(1000),
        coverage=Decimal("0.5"),
        slippage_bps=Decimal("1.2"),
        worst_price=Decimal("284.60"),
        impact_extra_bps=Decimal("0.4"),
        impact_extra_range_bps=None,
        estimated=False,
    )
    request = CheckRequest.model_validate(
        {**request_payload(quantity=1_000_000, orderType="market", price=None)}
    )

    value = _order_value_rub(walk, request, Decimal(1))

    # Цена в ответе — «284.5121» (четыре знака), и сумма обязана сойтись именно с ней.
    assert value == Decimal(1_000_000) * Decimal("284.5121")


async def test_order_value_matches_the_price_shown_in_the_response() -> None:
    """Сквозная сверка суммы с ценой ответа.

    Само правило округления цены держит синтетический
    `test_order_value_is_computed_from_the_price_shown_to_the_client`: у фикстуры средняя цена
    четырёхзначная, поэтому здесь округление — no-op и этот тест дефект не поймал бы.
    """
    response = await check_with(request_payload(quantity=500, orderType="market", price=None))
    execution = execution_of(response)
    shown_price = Decimal(execution["asIs"]["vwap"])
    lot_size = Decimal(str(response.instrument.lot_size))
    expected = (Decimal(500) * lot_size * shown_price).quantize(Decimal("0.0001"))

    assert Decimal(execution["orderValueRub"]) == expected


async def test_market_order_value_is_marked_estimated() -> None:
    """У рыночной заявки цены нет — сумма честно помечается оценкой."""
    response = await check_with(request_payload(orderType="market", price=None))

    assert execution_of(response)["orderValueEstimated"] is True


async def test_full_fill_status_and_remainder() -> None:
    response = await check_with(request_payload())
    execution = execution_of(response)

    assert execution["asIs"]["status"] == "full"
    assert execution["asIs"]["remainingLots"] == 0


async def test_limit_remainder_queues() -> None:
    """У лимитной заявки неисполненный остаток встаёт в очередь."""
    response = await check_with(request_payload(quantity=500))
    execution = execution_of(response)

    assert execution["asIs"]["status"] == "queued"
    assert execution["asIs"]["remainingLots"] == int(500 - execution["asIs"]["filledLots"]) > 0


async def test_market_remainder_is_partial() -> None:
    """У рыночной заявки неисполненный остаток не исполняется, а не висит в очереди."""
    response = await check_with(request_payload(quantity=500, orderType="market", price=None))
    execution = execution_of(response)

    assert execution["asIs"]["status"] == "partial"
    assert execution["asIs"]["remainingLots"] > 0


async def test_limit_below_the_book_rests_in_queue() -> None:
    """Лимитная цена ниже лучшего предложения: исполнения нет, но остаток встаёт в очередь.

    «Не исполнена» — это про рыночную заявку без объёма, а лимит вне рынка ждёт в книге.
    """
    payload = request_payload(price="300.00")
    response = await check_with(payload)
    execution = execution_of(response)

    assert execution["asIs"]["filledLots"] == 0
    assert execution["asIs"]["status"] == "queued"
    assert execution["asIs"]["remainingLots"] == int(payload["quantity"])


@pytest.mark.skipif(
    not ARTIFACT.exists(),
    reason="живой эталон C-032 ещё не записан (python3 -m app.tools.record_response_shape)",
)
def test_live_reference_matches_computed_values() -> None:
    """Живой ответ брокера — эталон и гейт полноты: правила одни с инструментом записи.

    Неполный артефакт не пропускается (отказы, меньше двенадцати записей, отсутствие
    сценария или расхождение величин — падение). Пропуск только когда артефакта нет вовсе.
    """
    from app.tools.verify_response_shape import validate

    data = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    problems = validate(data.get("responses") or [])

    assert not problems, "; ".join(problems[:6])


async def test_thresholds_are_the_same_object_the_checks_use() -> None:
    """Пороги в ответе — тот же Thresholds, что применяет расчёт, а не литералы интерфейса."""
    from app.checks.thresholds import Thresholds

    explicit = Thresholds()
    client = FakeClient(handlers())
    service = make_service(client)
    service.thresholds = explicit

    response = await service.check(CheckRequest.model_validate(request_payload()))
    view = response.thresholds

    assert view.share_warning == float(explicit.share_warning)
    assert view.share_info == float(explicit.share_info)
    assert view.sector_warning == float(explicit.sector_warning)
    assert view.sector_info == float(explicit.sector_info)
    assert view.margin_warning == float(explicit.margin_warning)
    assert view.margin_info == float(explicit.margin_info)
    assert view.slippage_info == float(explicit.slippage_info)
    assert view.slippage_warning == float(explicit.slippage_warning)
    assert view.costs_info == float(explicit.costs_info)
    assert view.costs_warning == float(explicit.costs_warning)
    assert view.event_horizon_days == explicit.event_horizon_days


async def test_thresholds_reflect_custom_values() -> None:
    """Другой набор порогов меняет и проверку, и ответ: литералов в ответе нет."""
    from decimal import Decimal

    from app.checks.thresholds import Thresholds

    custom = Thresholds(share_warning=Decimal("40"), costs_warning=Decimal("15"))
    client = FakeClient(handlers())
    service = make_service(client)
    service.thresholds = custom

    response = await service.check(CheckRequest.model_validate(request_payload()))
    concentration = next(flag for flag in response.flags if flag.id == "concentration")

    assert response.thresholds.share_warning == 40.0
    assert response.thresholds.costs_warning == 15.0
    assert concentration.severity == "warning"


def _reference_record(
    paper: str, scenario: str, *, filled: int, remaining: int, status: str
) -> dict:
    """Синтетическая запись в формате эталона: ровно те поля, что пишет рекордер."""
    ticker, class_code = paper.split("/")
    order_type = "market" if "market" in scenario else "limit"
    return {
        "label": f"{paper} {scenario}",
        "response": {
            "instrument": {"ticker": ticker, "classCode": class_code, "lotSize": 10},
            "order": {"quantity": 10, "orderType": order_type, "price": "250.10"},
            "execution": {
                "orderValueRub": "25010.00",
                "orderValueEstimated": False,
                "vwap": None,
                "asIs": {
                    "filledLots": filled,
                    "remainingLots": remaining,
                    "status": status,
                    "vwap": "250.10",
                },
                "is": {"feesBps": 4.0, "totalBps": 12.0},
            },
            "thresholds": {
                "shareInfo": 15.0,
                "shareWarning": 25.0,
                "sectorInfo": 30.0,
                "sectorWarning": 50.0,
                "marginWarning": 1.5,
                "marginInfo": 2.0,
                "slippageInfo": 3.0,
                "slippageWarning": 10.0,
                "costsInfo": 10.0,
                "costsWarning": 30.0,
                "eventHorizonDays": 5,
            },
            "alternative": {
                "expectedCostBps": 9.0,
                "deltaVsAsIsBps": 1.0 if filled else None,
                "queueAheadLots": 40,
                "volumeToPriceLots": 180,
            },
        },
    }


def _full_reference() -> list[dict]:
    records: list[dict] = []
    for index, paper in enumerate(
        ("SBER/TQBR", "TMOS@/SPBRU", "SU26238RMFS4/TQOB", "RU000A109X37/TQCB")
    ):
        for scenario in ("market_full", "market_deep", "limit_queue", "limit_crossing"):
            if scenario == "market_full":
                record = _reference_record(
                    paper, scenario, filled=10, remaining=0, status="full"
                )
            elif scenario == "market_deep":
                record = _reference_record(
                    paper, scenario, filled=6, remaining=4, status="partial"
                )
            elif scenario == "limit_queue":
                record = _reference_record(
                    paper, scenario, filled=0, remaining=10, status="queued"
                )
            else:
                record = _reference_record(
                    paper, scenario, filled=0, remaining=10, status="queued"
                )
            records.append(record)
    return records


def test_reference_validator_accepts_a_complete_artifact() -> None:
    from app.tools.verify_response_shape import validate

    assert validate(_full_reference()) == []


def test_reference_validator_rejects_duplicates_and_blank_thresholds() -> None:
    from app.tools.verify_response_shape import validate

    duplicated = _full_reference()
    duplicated[1] = dict(duplicated[0])
    assert any("повторяются метки" in item for item in validate(duplicated))

    blank = _full_reference()
    blank[0]["response"]["thresholds"]["shareInfo"] = 0
    assert any("порог shareInfo" in item for item in validate(blank))

    inverted = _full_reference()
    inverted[0]["response"]["thresholds"]["shareInfo"] = 30
    assert any("shareInfo/shareWarning" in item for item in validate(inverted))


def test_reference_validator_requires_delta_only_after_execution() -> None:
    from app.tools.verify_response_shape import validate

    unexecuted = _full_reference()
    unexecuted[2]["response"]["alternative"]["deltaVsAsIsBps"] = 1.0
    assert any("дельта при нулевом исполнении" in item for item in validate(unexecuted))

    nulled = _full_reference()
    nulled[2]["response"]["alternative"]["deltaVsAsIsBps"] = None
    assert validate(nulled) == []

    executed = _full_reference()
    executed[0]["response"]["alternative"]["deltaVsAsIsBps"] = 99.0
    assert any("дельта расходится" in item for item in validate(executed))

    missing = _full_reference()
    missing[0]["response"]["alternative"].pop("expectedCostBps")
    assert any("альтернатива без expectedCostBps" in item for item in validate(missing))
