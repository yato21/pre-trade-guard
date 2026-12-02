"""T-010: оркестрация /check — квалификация, fan-out, сборка ответа."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.api.schemas import CheckRequest
from app.service.check_service import CheckService
from app.service.errors import (
    InstrumentMissing,
    McpDown,
    QualificationRestricted,
    UnsupportedClass,
)
from fakes.mcp import FakeClient, handlers, q, request_payload


def make_service(client: FakeClient) -> CheckService:
    return CheckService(
        client=client,
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: __import__("uuid").UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )


async def test_happy_path_returns_full_contract() -> None:
    client = FakeClient(handlers())

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))

    assert response.contract_version == 1
    assert str(response.request_id) == "7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"
    assert [flag.id for flag in response.flags] == ["slippage", "concentration", "margin", "costs", "eligibility"]
    assert response.alternative is not None
    assert response.execution.is_.total_bps > 0
    assert response.execution.as_is.coverage == 1
    assert any("верхняя граница" in warning for warning in response.warnings)
    # Точное равенство с числом вызовов ломалось от любого служебного вызова: важно, что
    # источники есть и что у каждого флага они непустые.
    assert response.sources, "у проверки есть источники"
    for flag in response.flags:
        assert flag.sources, f"флаг {flag.id} без источников"


async def test_profile_is_queried_first() -> None:
    client = FakeClient(handlers())

    await make_service(client).check(CheckRequest.model_validate(request_payload()))

    assert client.calls[0] == "invest_get_user_info"


async def test_restricted_client_stops_before_market_data() -> None:
    payloads = handlers()
    payloads["invest_get_user_info"] = {"qualStatus": "QUAL_STATUS_QUALIFIED", "qualifiedForWorkWith": ["bond"]}
    client = FakeClient(payloads)

    with pytest.raises(QualificationRestricted) as error:
        await make_service(client).check(CheckRequest.model_validate(request_payload()))

    assert "invest_get_orderbook" not in client.calls
    assert "invest_get_candles" not in client.calls
    assert "invest_get_portfolio" not in client.calls
    assert "300.15" not in str(error.value)
    assert error.value.status == 403


async def test_missing_candles_degrade_to_warning_not_error() -> None:
    client = FakeClient(handlers(), fail=frozenset({"invest_get_candles"}))

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))

    assert response.alternative is None
    assert any("Альтернатива не построена" in warning for warning in response.warnings)
    assert any("Нет минутных свечей" in warning for warning in response.warnings)


async def test_mcp_failure_maps_to_unavailable() -> None:
    client = FakeClient(handlers(), fail=frozenset({"invest_get_portfolio"}))

    with pytest.raises(McpDown):
        await make_service(client).check(CheckRequest.model_validate(request_payload()))


async def test_point_currency_maps_to_unsupported_class() -> None:
    payloads = handlers()
    payloads["invest_get_share"] = {**payloads["invest_get_share"], "currency": "pt"}
    client = FakeClient(payloads)

    with pytest.raises(UnsupportedClass):
        await make_service(client).check(CheckRequest.model_validate(request_payload()))


async def test_missing_instrument_is_not_found() -> None:
    payloads = handlers()
    payloads["invest_get_share"] = {}
    payloads["invest_get_bond"] = {}
    client = FakeClient(payloads)

    with pytest.raises(InstrumentMissing):
        await make_service(client).check(CheckRequest.model_validate(request_payload()))


async def test_margin_without_rate_is_marked_info() -> None:
    client = FakeClient(handlers(invest_get_risk_rates={"rates": []}))

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    margin = next(flag for flag in response.flags if flag.id == "margin")

    assert margin.severity == "info"
    assert margin.estimated is True
    assert "риск-ставка" in margin.message


async def test_unqualified_status_and_missing_profile_stop_before_market() -> None:
    for profile in (
        {"qualStatus": "QUAL_STATUS_UNQUALIFIED", "qualifiedForWorkWith": ["share"]},
        {},
    ):
        payloads = handlers()
        payloads["invest_get_user_info"] = profile
        client = FakeClient(payloads)

        with pytest.raises(QualificationRestricted):
            await make_service(client).check(CheckRequest.model_validate(request_payload()))

        assert "invest_get_orderbook" not in client.calls
        assert "invest_get_portfolio" not in client.calls


async def test_limit_below_ask_reports_no_fill_instead_of_full_execution() -> None:
    client = FakeClient(handlers())

    response = await make_service(client).check(
        CheckRequest.model_validate(request_payload(price="300.10"))
    )

    assert response.execution.as_is.filled_lots == 0
    assert response.execution.as_is.coverage == 0
    assert response.execution.as_is.vwap == "300.1"
    assert response.execution.is_.total_bps == 0
    assert any("Немедленного исполнения нет" in warning for warning in response.warnings)


async def test_limit_caps_partial_fill_and_keeps_remainder_in_order() -> None:
    client = FakeClient(handlers())

    response = await make_service(client).check(
        CheckRequest.model_validate(request_payload(price="300.15", quantity=300))
    )

    assert response.execution.as_is.filled_lots == 200
    assert float(response.execution.as_is.coverage) == pytest.approx(2 / 3, abs=1e-4)
    assert response.execution.as_is.estimated is True
    assert any("исполняется частично" in warning for warning in response.warnings)

async def test_concentration_uses_broker_portfolio_not_own_funds() -> None:
    """Доля считается от стоимости портфеля по брокеру, а не от собственных средств (C-039).

    На маржинальном счёте бумаг больше, чем своих денег: деление на собственные средства давало
    696% вместо доли в портфеле (замер 30.11.2026). База — `totalAmountPortfolio`; сделка меняет
    состав портфеля, но не его стоимость, поэтому знаменатель один до и после.
    """
    handlers_map = handlers()
    # Позиция SBER — 50 бумаг по 300.1 ₽ = 15 005 ₽; портфель по брокеру — 20 000 ₽.
    handlers_map["invest_get_portfolio"] = {
        **handlers_map["invest_get_portfolio"],
        "totalAmountPortfolio": q("20000"),
    }
    client = FakeClient(handlers_map)

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    concentration = next(flag for flag in response.flags if flag.id == "concentration")
    share_after = Decimal(str(concentration.values["shareAfter"]))
    assets = Decimal("50") * Decimal("300.1")
    base = Decimal("20000")
    order_value = Decimal(response.order.quantity) * Decimal(response.instrument.lot_size) * Decimal(response.book.mid)
    expected = (assets + order_value) / base * Decimal(100)

    assert abs(share_after - expected) < Decimal("0.01"), (
        f"доля {share_after} не равна доле в портфеле {expected}"
    )
    # База и её источник видны в ответе: доля не «прыгает» между расчётами молча.
    assert concentration.values["baseRub"] == float(base)
    assert concentration.values["baseSourceCode"] == 1.0


async def test_share_of_an_order_bigger_than_portfolio_is_named_in_words() -> None:
    """Заявка больше портфеля: доля честно больше 100%, а текст называет, во сколько раз (C-039)."""
    response = await make_service(FakeClient(handlers())).check(
        CheckRequest.model_validate(request_payload(quantity=100_000, price="300.15"))
    )

    concentration = next(flag for flag in response.flags if flag.id == "concentration")
    share_after = Decimal(str(concentration.values["shareAfter"]))

    assert share_after > Decimal("100")
    assert "позиция после сделки больше портфеля" in concentration.message
    # База — сумма позиций: поля брокера в фикстуре нет, и источник это показывает.
    assert concentration.values["baseSourceCode"] == 2.0


async def test_share_names_position_when_it_is_already_bigger_than_portfolio() -> None:
    """Позиция больше портфеля (плечо): текст говорит о позиции, а не о заявке (C-039)."""
    handlers_map = handlers()
    # Позиция 15 005 ₽ при портфеле 10 000 ₽: больше портфеля ещё до заявки.
    handlers_map["invest_get_portfolio"] = {
        **handlers_map["invest_get_portfolio"],
        "totalAmountPortfolio": q("10000"),
    }
    client = FakeClient(handlers_map)

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    concentration = next(flag for flag in response.flags if flag.id == "concentration")

    assert Decimal(str(concentration.values["shareAfter"])) > Decimal("100")
    assert concentration.values["baseSourceCode"] == 1.0
    assert "позиция после сделки больше портфеля" in concentration.message


async def test_recall_requires_the_same_request_body() -> None:
    """Кэш проверок сверяется с телом запроса, а не только с заголовком X-Check-Id.

    Иначе клиент с устаревшим идентификатором получил бы аномалии, числа и requestId
    другой заявки и другого счёта (нашло ретро-ревью 30.11.2026).
    """
    client = FakeClient(handlers())
    service = make_service(client)
    first = CheckRequest.model_validate(request_payload())
    other = CheckRequest.model_validate({**request_payload(), "quantity": 9999})

    response = await service.check(first)
    check_id = response.request_id

    assert service.recall(check_id, first) is response, "своя заявка берётся из кэша"
    assert service.recall(check_id, other) is None, "чужая заявка считать заново"
    assert service.recall(check_id, first.model_copy(update={"account_id": "acc-2"})) is None
    assert service.recall(None, first) is None

async def test_margin_flag_reports_threshold_state_without_inventing_numbers() -> None:
    """Флаг маржи различает «порог задан» и «порога нет», не показывая выдуманных отношений.

    На счёте без начальной маржи (песочница) наше отношение покрытия давало тысячи раз, а порога
    требования у брокера нет вовсе — в ответе должен быть признак, а не число (C-031).
    """
    handlers_map = handlers()
    handlers_map["invest_get_broker_account_margin"] = {
        **handlers_map["invest_get_broker_account_margin"],
        "startingMargin": q("0"),
        "minimalMargin": q("0"),
        "fundsSufficiencyLevel": q("2"),
        "amountOfMissingFunds": q("0"),
    }
    client = FakeClient(handlers_map)

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    margin = next(flag for flag in response.flags if flag.id == "margin")

    assert "sufficiency" not in margin.values, "выдуманное отношение не показываем"
    assert margin.values["thresholdNotSet"] == 1.0
    assert margin.values["marginRub"] > 0, "ГО заявки остаётся в ответе"
    assert "distanceToCallRub" not in margin.values


async def test_margin_flag_reports_distance_when_threshold_is_set() -> None:
    """Когда брокер задал минимальную маржу, в ответе есть расстояние и доля ликвидной части."""
    handlers_map = handlers()
    handlers_map["invest_get_broker_account_margin"] = {
        **handlers_map["invest_get_broker_account_margin"],
        "liquidPortfolio": q("100000"),
        "startingMargin": q("25000"),
        "minimalMargin": q("12500"),
    }
    client = FakeClient(handlers_map)

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    margin = next(flag for flag in response.flags if flag.id == "margin")

    assert margin.values["distanceToCallRub"] == 87500.0
    assert margin.values["distanceToCallShare"] == 0.875
    assert "thresholdNotSet" not in margin.values

async def test_concentration_is_not_marked_estimated_when_data_is_complete() -> None:
    """Пометка «оценка» у концентрации больше не зашита: точные данные — без пометки."""
    client = FakeClient(handlers())

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    concentration = next(flag for flag in response.flags if flag.id == "concentration")

    assert concentration.estimated is False, "точная доля не должна называться оценкой"


async def test_concentration_is_marked_estimated_when_sectors_are_incomplete() -> None:
    """Данных о секторах не хватает — концентрация честно помечена оценкой."""
    client = FakeClient(handlers(), fail=frozenset({"invest_get_asset", "invest_get_brand"}))

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    concentration = next(flag for flag in response.flags if flag.id == "concentration")

    assert concentration.estimated is True

async def test_concentration_is_estimated_when_instrument_sector_is_missing() -> None:
    """Сектор покупаемой бумаги не получен — флаг обязан пометить оценку.

    Норматив C-001-R2: «при отсутствии сектора флаг помечается estimated=true». Иначе флаг
    утверждал бы точность, хотя доля сектора не посчитана вовсе (блокер ревью правки).
    """
    base = handlers()

    def share(arguments: dict[str, Any]) -> dict[str, Any]:
        if arguments.get("instrumentId") == "GAZP":
            # assetUid не отдаём: сектор бумаги получить нечем
            return {
                "ticker": "GAZP",
                "classCode": "TQBR",
                "instrumentUid": "uid-gazp",
                "lot": 10,
                "minPriceIncrement": {"units": "0", "nano": 10_000_000},
                "currency": "rub",
                "apiTradeAvailableFlag": True,
                "instrumentKind": "INSTRUMENT_TYPE_SHARE",
            }
        return base["invest_get_share"]

    client = FakeClient({**base, "invest_get_share": share})
    request = CheckRequest.model_validate(
        request_payload(instrument={"ticker": "GAZP", "classCode": "TQBR"})
    )

    response = await make_service(client).check(request)
    concentration = next(flag for flag in response.flags if flag.id == "concentration")

    assert concentration.estimated is True, "без сектора бумаги точность не утверждается"
    assert "sectorAfter" not in concentration.values
    assert any("Сектор бумаги не получен" in warning for warning in response.warnings)


async def test_near_event_does_not_raise_costs_but_stays_visible() -> None:
    """Событие при низких издержках: флаг издержек спокоен, событие видно аномалией.

    Это суть правки: причина предупреждения — издержки, а событие — отдельная новость,
    со своей важностью и текстом.
    """
    base = handlers()
    base["invest_get_share_dividends"] = {
        "dividends": [
            {
                "declaredDate": "2026-11-10",
                "lastBuyDate": "2026-11-18",
                "recordDate": "2026-11-19",
                "paymentDate": "2026-11-20",
                "dividendNet": q("10"),
                "dividendType": "DIVIDEND_TYPE_REGULAR",
            }
        ]
    }
    client = FakeClient(base)

    response = await make_service(client).check(CheckRequest.model_validate(request_payload()))
    costs = next(flag for flag in response.flags if flag.id == "costs")

    assert costs.values["eventDays"] == 3.0
    assert costs.severity == "ok", "низкие издержки не становятся предупреждением из-за события"
    assert any(anomaly.kind == "near_event" for anomaly in response.anomalies)
    assert "Событие по бумаге" in costs.message
