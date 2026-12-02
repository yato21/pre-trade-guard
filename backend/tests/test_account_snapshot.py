"""T-005: счётный снимок — портфель, маржа, риск-ставки, комиссия, сектор, события, профиль."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.account.snapshot import (
    MarginMetrics,
    AccountError,
    build_account_snapshot,
    days_until,
    parse_bond_events,
    parse_dividends,
    parse_margin,
    parse_order_price,
    parse_portfolio,
    parse_profile,
    parse_risk_rates,
    parse_sector,
    select_risk_rate,
)
from app.mcp.client import MCPUnavailable
from fakes.mcp import FakeClient, q


def portfolio_payload() -> dict[str, Any]:
    return {
        "accountId": "acc-1",
        "totalAmountShares": q("3151", 500_000_000),
        "totalAmountBonds": q("120"),
        "totalAmountCurrencies": q("5000"),
        "positions": [
            {
                "instrumentUid": "uid-1",
                "ticker": "SBER",
                "classCode": "TQBR",
                "quantity": q("10"),
                "currentPrice": q("300", 100_000_000),
                "instrumentType": "share",
            },
            {
                "instrumentUid": "uid-cash",
                "ticker": "RUB",
                "classCode": "CURRENCY",
                "quantity": q("5000"),
                "currentPrice": q("1"),
                "instrumentType": "currency",
            },
        ],
    }


def margin_payload() -> dict[str, Any]:
    return {
        "liquidPortfolio": q("100000"),
        "startingMargin": q("25000"),
        "minimalMargin": q("12000"),
        "fundsSufficiencyLevel": q("4"),
        "amountOfMissingFunds": q("0"),
    }


def risk_rates_payload() -> dict[str, Any]:
    return {
        "rates": [
            {"riskLevelCode": "1", "longRiskRate": q("0", 200_000_000), "shortRiskRate": q("0", 250_000_000), "maxLots": 100},
            {"riskLevelCode": "2", "longRiskRate": q("0", 350_000_000), "shortRiskRate": q("0", 400_000_000), "maxLots": 50},
        ]
    }


def default_handlers() -> dict[str, Any]:
    return {
        "invest_get_portfolio": portfolio_payload(),
        "invest_get_broker_account_margin": margin_payload(),
        "invest_get_risk_rates": risk_rates_payload(),
        "invest_get_order_price": {"commission": q("0", 450_000_000)},
        "invest_get_asset": {"asset": {"ticker": "SBER", "brand": {"uid": "brand-1"}}},
        "invest_get_brand": {"brand": {"sector": "financial"}},
        "invest_get_share": lambda args: {
            "instrument": {
                "assetUid": f"asset-{args.get('instrumentId')}",
                "ticker": args.get("instrumentId"),
            }
        },
        "invest_get_share_dividends": {
            "dividends": [{"dividendNet": q("18", 300_000_000), "paymentDate": "2026-11-20T00:00:00Z"}]
        },
        "invest_get_bond_events": {"events": [{"eventType": "coupon", "date": "2026-11-19"}]},
        "invest_get_user_info": {
            "qualStatus": "QUAL_STATUS_QUALIFIED",
            "qualifiedForWorkWith": ["share", "bond"],
        },
    }


async def build(client: FakeClient, **overrides: Any) -> Any:
    arguments = {
        "account_id": "acc-1",
        "ticker": "SBER",
        "class_code": "TQBR",
        "instrument_uid": "uid-1",
        "direction": "buy",
        "quantity": 100,
        "price": Decimal("300.10"),
        "risk_level_code": "1",
        "asset_uid": "asset-1",
    }
    arguments.update(overrides)
    return await build_account_snapshot(client, **arguments)


def test_parse_portfolio_converts_to_decimal_and_skips_cash() -> None:
    portfolio = parse_portfolio(portfolio_payload())

    assert portfolio.account_id == "acc-1"
    assert len(portfolio.positions) == 1
    position = portfolio.positions[0]
    assert position.quantity == Decimal("10")
    assert position.current_price == Decimal("300.1")
    assert position.value == Decimal("3001.0")


def test_parse_portfolio_reads_broker_portfolio_value() -> None:
    """База доли — `totalAmountPortfolio` брокера; без поля — сумма позиций (C-039)."""
    payload = portfolio_payload()
    payload["totalAmountPortfolio"] = q("20000")

    portfolio = parse_portfolio(payload)
    assert portfolio.total_value == Decimal("20000")
    assert portfolio.portfolio_base() == (Decimal("20000"), "broker")

    without_total = parse_portfolio(portfolio_payload())
    assert without_total.total_value is None
    assert without_total.portfolio_base() == (Decimal("3001.0"), "assets")


def test_portfolio_base_ignores_zero_total_and_falls_back() -> None:
    """Нулевой итог — не «портфель», а сигнал считать от активов: источник виден в базе."""
    payload = portfolio_payload()
    payload["totalAmountPortfolio"] = q("0")

    portfolio = parse_portfolio(payload)
    assert portfolio.total_value == Decimal("0")
    assert portfolio.portfolio_base() == (Decimal("3001.0"), "assets")


def test_parse_portfolio_requires_account() -> None:
    with pytest.raises(AccountError):
        parse_portfolio({})


def test_parse_margin_and_sufficiency_after_trade() -> None:
    margin = parse_margin(margin_payload())

    assert margin.liquid_portfolio == Decimal("100000")
    assert margin.starting_margin == Decimal("25000")
    assert margin.sufficiency_after(Decimal("0")) == Decimal("4")
    assert margin.sufficiency_after(Decimal("-25000")) is None


def test_risk_rate_selected_by_client_category() -> None:
    rates = parse_risk_rates(risk_rates_payload())

    selected, estimated = select_risk_rate(rates, "2")

    assert selected is not None
    assert selected.long_rate == Decimal("0.35")
    assert estimated is False


def test_empty_category_falls_back_to_worst_long_and_marks_estimate() -> None:
    rates = parse_risk_rates(risk_rates_payload())

    selected, estimated = select_risk_rate(rates, "")

    assert selected is not None
    assert selected.risk_level_code == "2"
    assert estimated is True
    assert select_risk_rate((), "1") == (None, True)


def test_order_price_reads_commission() -> None:
    """Комиссия из invest_get_order_price переводится в Decimal."""
    share = parse_order_price({"commission": q("0", 450_000_000)})

    assert share.commission == Decimal("0.45")


def test_sector_from_brand_then_asset_and_none() -> None:
    assert parse_sector({"asset": {}}, {"brand": {"sector": "financial"}}) == "financial"
    assert parse_sector({"asset": {"sector": "it"}}, None) == "it"
    assert parse_sector(None, None) is None
    assert parse_sector({"asset": {}}, {"brand": {}}) is None


def test_empty_calendars_are_normal() -> None:
    assert parse_dividends({}) == ()
    assert parse_bond_events({}) == ()


def test_dividends_and_bond_events_are_parsed() -> None:
    dividends = parse_dividends(
        {"dividends": [{"dividendNet": q("18", 300_000_000), "paymentDate": "2026-11-20T00:00:00Z"}]}
    )
    events = parse_bond_events({"events": [{"eventType": "coupon", "date": "2026-11-19"}]})

    assert dividends[0].net == Decimal("18.3")
    assert dividends[0].payment_date == date(2026, 11, 20)
    assert events[0].kind == "coupon"
    assert events[0].at == date(2026, 11, 19)


def test_profile_reports_qualification() -> None:
    profile = parse_profile(
        {"qualStatus": "QUAL_STATUS_QUALIFIED", "qualifiedForWorkWith": ["share", "bond"]}
    )

    assert profile.qual_status == "QUAL_STATUS_QUALIFIED"
    assert profile.may_trade("share") is True
    assert profile.may_trade("option") is False
    assert parse_profile({}).may_trade("share") is False
    assert parse_profile({"qualStatus": "QUAL_STATUS_QUALIFIED"}).may_trade("share") is True
    assert parse_profile({"qualifiedForWorkWith": ["russian_shares"]}).may_trade("share") is True
    assert parse_profile({"qualStatus": False, "qualifiedForWorkWith": ["russian_shares"]}).may_trade("share") is True
    assert parse_profile({"qualStatus": "QUAL_STATUS_UNQUALIFIED", "qualifiedForWorkWith": ["share"]}).may_trade("share") is False
    assert parse_profile({"qualifiedForWorkWith": ["bond"]}).may_trade("share") is False


def test_days_until_picks_nearest_event_in_horizon() -> None:
    today = date(2026, 11, 17)

    assert days_until([None, date(2026, 11, 25), date(2026, 11, 19)], today) == 2
    assert days_until([None], today) is None
    assert days_until([date(2026, 12, 1)], today) is None


async def test_build_account_snapshot_collects_everything() -> None:
    client = FakeClient(default_handlers())

    snapshot = await build(client)

    assert snapshot.portfolio.account_id == "acc-1"
    assert snapshot.margin.starting_margin == Decimal("25000")
    assert snapshot.risk_rate is not None
    assert snapshot.risk_rate.long_rate == Decimal("0.2")
    assert snapshot.risk_rate_estimated is False
    assert snapshot.order_price.commission == Decimal("0.45")
    assert snapshot.sector == "financial"
    assert snapshot.dividends[0].net == Decimal("18.3")
    assert snapshot.bond_events[0].kind == "coupon"
    assert snapshot.profile.qual_status == "QUAL_STATUS_QUALIFIED"
    assert snapshot.warnings == ()
    # Сектор позиции собран справочной цепочкой, а денежная позиция в бумажные не попала.
    # 10 бумаг по цене позиции 300.10 — итог по сектору financial.
    assert snapshot.sector_totals.get("financial") == Decimal("3001.0")
    assert snapshot.sectors_complete is True


async def test_missing_risk_category_produces_warning() -> None:
    client = FakeClient(default_handlers())

    snapshot = await build(client, risk_level_code="")

    assert snapshot.risk_rate_estimated is True
    assert snapshot.risk_rate.long_rate == Decimal("0.35")
    assert any("Категория риска" in warning for warning in snapshot.warnings)


async def test_missing_sector_and_calendar_degrade_to_warnings() -> None:
    client = FakeClient(default_handlers(), fail=frozenset({"invest_get_asset", "invest_get_brand"}))

    snapshot = await build(client)

    assert snapshot.sector is None
    assert any("Сектор" in warning for warning in snapshot.warnings)
    assert snapshot.sectors_complete is False, "без справочника секторы позиций неполные"
    assert snapshot.dividends[0].net == Decimal("18.3")


async def test_missing_portfolio_is_an_error() -> None:
    client = FakeClient(default_handlers(), fail=frozenset({"invest_get_portfolio"}))

    with pytest.raises(MCPUnavailable):
        await build(client)


# ── C-016: полный разбор дивидендов и отсутствие новых вызовов MCP ──


async def test_dividends_are_parsed_fully() -> None:
    """Дивиденды читаются целиком: даты решения, отсечки и покупки, сумма, доходность, регулярность."""
    client = FakeClient({
        **default_handlers(),
        "invest_get_share_dividends": {
            "dividends": [{
                "dividendNet": q("535"),
                "paymentDate": "2026-12-23",
                "declaredDate": "2026-11-21",
                "lastBuyDate": "2026-12-08",
                "recordDate": "2026-12-09",
                "regularity": "Annual",
                "yieldValue": {"value": "9.05"},
            }]
        },
    })

    snapshot = await build(client)
    event = snapshot.dividends[0]

    assert event.last_buy_date.isoformat() == "2026-12-08"
    assert event.record_date.isoformat() == "2026-12-09"
    assert event.declared_date.isoformat() == "2026-11-21"
    assert event.payment_date.isoformat() == "2026-12-23"
    assert event.dividend_yield == Decimal("9.05")
    assert event.regularity == "Annual"
    assert snapshot.dividends_checked is True


async def test_missing_dividend_fields_stay_empty_and_checked_flag_marks_failure() -> None:
    """Пустые поля остаются пустыми, а отказ инструмента помечается как непроверенные данные."""
    client = FakeClient(default_handlers(), fail=frozenset({"invest_get_share_dividends"}))

    snapshot = await build(client)

    assert snapshot.dividends == ()
    assert snapshot.dividends_checked is False


async def test_no_new_mcp_calls_for_dividends() -> None:
    """Дивиденды приходят из того же ответа: ровно один запрос и одна справочная цепочка.

    Точный набор инструментов здесь не фиксируется: любой служебный вызов ломал тест, хотя
    поведение (дивиденды не запрашиваются повторно) не менялось.
    """
    client = FakeClient(default_handlers())

    await build(client)

    called = client.calls
    paper_positions = 1  # в portfolio_payload ровно одна бумажная позиция

    assert called.count("invest_get_share_dividends") == 1, "дивиденды запрашиваются ровно один раз"
    # Справочная цепочка позиции начинается с карточки бумаги: одна цепочка на позицию.
    # Актив и бренд дополнительно нужны самой заявке, поэтому их число не фиксируется.
    assert called.count("invest_get_share") == paper_positions, "на бумажную позицию — одна цепочка"
    assert called.count("invest_get_brand") >= paper_positions, "сектор позиции действительно узнаётся"


# ── C-017: бумажные позиции и их секторы ──


def test_money_position_is_not_a_share() -> None:
    """Денежная позиция не считается бумажной: брокер тип инструмента не отдаёт."""
    from app.account.snapshot import _is_money_position, _share_positions

    portfolio = parse_portfolio(portfolio_payload(), account_id="acc-1")
    shares = _share_positions(portfolio)

    assert _is_money_position("RUB000UTSTOM", "CETS") is True
    assert _is_money_position("RUB", "CURRENCY") is True
    assert _is_money_position("SBER", "TQBR") is False
    assert [position.instrument_uid for position in shares] == ["uid-1"]


async def test_sector_limit_stops_lookups() -> None:
    """Предел справочных вызовов соблюдается: сверх него секторы не запрашиваются."""
    client = FakeClient(default_handlers())

    snapshot = await build(client, sector_lookup_limit=0)

    assert snapshot.sector_totals == {}
    assert snapshot.sectors_complete is False
    assert "invest_get_share" not in client.calls


async def test_sector_lookup_marks_incomplete_when_position_sector_missing() -> None:
    """Если сектор позиции не получен, снимок помечает данные неполными."""
    handlers = default_handlers()
    handlers["invest_get_share"] = {"instrument": {}}
    client = FakeClient(handlers)

    snapshot = await build(client)

    assert snapshot.sector_totals == {}
    assert snapshot.sectors_complete is False

async def test_sector_falls_back_to_asset_when_brand_has_no_sector() -> None:
    """Сектор берётся из актива, если у бренда его нет.

    Сведение двух цепочек сектора сделало `_sector_for` мягче: раньше при пустом бренде
    сектор позиции терялся и `sectors_complete` становился False, теперь используется
    сектор актива. Тест фиксирует это осознанное расширение охвата.
    """
    handlers = default_handlers()
    handlers["invest_get_asset"] = {"asset": {"ticker": "SBER", "sector": "financial"}}
    handlers["invest_get_brand"] = {}
    client = FakeClient(handlers)

    snapshot = await build(client)

    assert snapshot.sector_totals.get("financial") == Decimal("3001.0")
    assert snapshot.sectors_complete is True

async def test_sources_order_is_stable_and_documented() -> None:
    """Порядок записей в журнале источников закреплён: состав и последовательность стабильны.

    Параллельные обращения к брокеру не должны менять порядок ответа: у каждого вызова свой
    журнал, слияние идёт в фиксированном порядке, а справочная цепочка сектора по позициям
    дописывается после группы (решено владельцем 30.11 — порядок признан намеренным).
    """
    client = FakeClient(default_handlers())
    snapshot = await build_account_snapshot(
        client,
        account_id="acc-1",
        ticker="SBER",
        class_code="TQBR",
        instrument_uid="uid-1",
        direction="buy",
        quantity=100,
        price=Decimal("300.15"),
        risk_level_code="1",
        asset_uid="asset-1",
    )

    tools = [record["tool"] for record in snapshot.sources]
    assert tools == [
        "invest_get_portfolio",
        "invest_get_broker_account_margin",
        "invest_get_risk_rates",
        "invest_get_order_price",
        # сектор самой бумаги: актив и бренд
        "invest_get_asset",
        "invest_get_brand",
        # дивиденды и события облигаций — в той же параллельной группе
        "invest_get_share_dividends",
        "invest_get_bond_events",
        # справочная цепочка позиций — после группы, в порядке позиций
        "invest_get_share",
        "invest_get_asset",
        "invest_get_brand",
        # профиль счёта читается отдельно, уже после снимка
        "invest_get_user_info",
    ], "порядок источников изменился: параллельные вызовы не должны его перемешивать"

def test_parse_margin_reads_all_broker_fields() -> None:
    """Все маржинальные поля брокера дочитываются, а не только два (C-031)."""
    margin = parse_margin(
        {
            "liquidPortfolio": q("746308.645275"),
            "startingMargin": q("0"),
            "minimalMargin": q("100000"),
            "fundsSufficiencyLevel": q("2"),
            "amountOfMissingFunds": q("0"),
            "correctedMargin": q("5000"),
        }
    )

    assert margin.liquid_portfolio == Decimal("746308.645275")
    assert margin.starting_margin == Decimal("0")
    assert margin.minimal_margin == Decimal("100000")
    assert margin.funds_sufficiency_level == Decimal("2")
    assert margin.amount_of_missing_funds == Decimal("0")
    assert margin.corrected_margin == Decimal("5000")


def test_margin_call_distance_and_level() -> None:
    """Расстояние до требования и уровень по формуле брокера считаются вручную проверяемо."""
    margin = MarginMetrics(
        liquid_portfolio=Decimal("100000"),
        starting_margin=Decimal("25000"),
        minimal_margin=Decimal("12500"),
    )

    assert margin.call_threshold_set is True
    assert margin.distance_to_call() == Decimal("87500")
    # (100000 − 12500) / (25000 + 5000 − 12500) = 87500 / 17500 = 5
    assert margin.level_after(Decimal("5000")) == Decimal("5")


def test_margin_without_threshold_gives_no_number() -> None:
    """Порог не задан — расстояния нет: иначе «liquid − 0» читалось бы как «до требования вся сумма»."""
    margin = MarginMetrics(
        liquid_portfolio=Decimal("746308"),
        starting_margin=Decimal("0"),
        minimal_margin=Decimal("0"),
    )

    assert margin.call_threshold_set is False
    assert margin.distance_to_call() is None
    assert margin.level_after(Decimal("59")) is None


def test_margin_level_requires_starting_margin() -> None:
    """Без начальной маржи шкала брокера не определена: уровень не выдумываем."""
    margin = MarginMetrics(
        liquid_portfolio=Decimal("100000"),
        starting_margin=Decimal("0"),
        minimal_margin=Decimal("10000"),
    )

    assert margin.distance_to_call() == Decimal("90000")
    assert margin.level_after(Decimal("1000")) is None
