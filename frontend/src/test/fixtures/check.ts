import { type CheckResponse, type Flag } from "@/api/types";

export const checkFixture: CheckResponse = {
  contractVersion: 1,
  requestId: "6c1b0c9e-4f2a-4d7b-9e3a-1f5c8d2b7a40",
  latencyMs: 151,
  snapshotAt: "2026-11-17T12:50:00Z",
  instrument: {
    ticker: "RNFT",
    classCode: "TQBR",
    instrumentUid: "b7e4f1a2-6c3d-4e5f-8a9b-0c1d2e3f4a5b",
    lotSize: 1,
    tickSize: "0.01",
    priceCurrency: "RUB",
  },
  order: {
    direction: "buy",
    quantity: 500,
    orderType: "limit",
    price: "88",
  },
  book: {
    bestBid: "87.6",
    bestAsk: "87.65",
    mid: "87.625",
    spreadBps: 5.71,
    bidLevels: 20,
    askLevels: 18,
    limitUp: "96.39",
    limitDown: "78.86",
    estimated: false,
  },
  execution: {
    orderValueRub: "44000.00",
    orderValueEstimated: false,
    asIs: {
      vwap: "87.9",
      slippageBps: 31.39,
      worstPrice: "88",
      filledLots: 500,
      coverage: 1,
      impactExtraBps: 0,
      impactExtraRangeBps: null,
      estimated: false,
      status: "full",
      remainingLots: 0,
    },
    is: {
      totalBps: 34.2,
      delayBps: 2.85,
      impactBps: 28.53,
      opportunityBps: 0,
      feesBps: 2.82,
      timingBps: 0,
      totalRub: "1498.65",
    },
  },
  alternative: {
    price: "87.6",
    expectedFillProbability: 0.62,
    expectedCostBps: 12.4,
    deltaVsAsIsBps: -18.98,
    horizonMinutes: 5,
    gridSize: 25,
    estimated: true,
    queueAheadLots: 40,
    volumeToPriceLots: 180,
    depthTruncated: false,
  },
  thresholds: {
    shareWarning: 25,
    shareInfo: 15,
    sectorWarning: 50,
    sectorInfo: 30,
    marginWarning: 1.5,
    marginInfo: 2,
    slippageInfo: 3,
    slippageWarning: 10,
    costsInfo: 10,
    costsWarning: 30,
    eventHorizonDays: 5,
  },
  flags: [
    {
      id: "slippage",
      severity: "warning",
      values: {
        slippageBps: 31.39,
      },
      message:
        "Проскальзывание 31.39 б.п. не ниже предупредительного порога 10.00.",
      sources: [
        {
          tool: "invest_get_orderbook",
          at: "2026-11-17T12:50:00Z",
          cached: false,
        },
      ],
      estimated: false,
    },
    {
      id: "concentration",
      severity: "info",
      values: {
        shareAfter: 18.4,
        sectorAfter: 32.1,
      },
      message:
        "Концентрация: доля бумаги после сделки 18.40 процента при пороге 25.00; доля сектора 32.10 процента при пороге 50.00.",
      sources: [
        {
          tool: "invest_get_portfolio",
          at: "2026-11-17T12:49:44Z",
          cached: true,
        },
      ],
      estimated: true,
    },
    {
      id: "margin",
      severity: "ok",
      values: {
        sufficiency: 3.4,
        marginRub: 5210,
      },
      message: "Уровень достаточности после сделки 3.40 выше 2.00.",
      sources: [
        {
          tool: "invest_get_portfolio",
          at: "2026-11-17T12:49:44Z",
          cached: true,
        },
        {
          tool: "invest_get_risk_rates",
          at: "2026-11-17T12:49:44Z",
          cached: true,
        },
      ],
      estimated: false,
    },
    {
      id: "costs",
      severity: "ok",
      values: {
        totalBps: 34.2,
        feesBps: 2.82,
        slippageBps: 31.39,
      },
      message:
        "Полные издержки 34.20 б.п. при комиссии 2.82 б.п.",
      sources: [
        {
          tool: "invest_get_orderbook",
          at: "2026-11-17T12:50:00Z",
          cached: false,
        },
        {
          tool: "invest_get_candles",
          at: "2026-11-17T12:49:58Z",
          cached: false,
        },
      ],
      estimated: false,
    },
    {
      id: "eligibility",
      severity: "info",
      values: {
        statusNormal: 1,
        orderTypeAvailable: 1,
        apiTradingAvailable: 1,
      },
      message:
        "Право на сделку: торговый статус SECURITY_TRADING_STATUS_NORMAL_TRADING, тип заявки limit доступен; статус получен из кэша.",
      sources: [
        {
          tool: "invest_get_share",
          at: "2026-11-17T12:49:42Z",
          cached: true,
        },
        {
          tool: "invest_get_trading_statuses",
          at: "2026-11-17T12:49:45Z",
          cached: true,
        },
      ],
      estimated: false,
    },
  ],
  sources: [
    {
      tool: "invest_get_share",
      at: "2026-11-17T12:49:42Z",
      cached: true,
    },
    {
      tool: "invest_get_portfolio",
      at: "2026-11-17T12:49:44Z",
      cached: true,
    },
    {
      tool: "invest_get_risk_rates",
      at: "2026-11-17T12:49:44Z",
      cached: true,
    },
    {
      tool: "invest_get_trading_statuses",
      at: "2026-11-17T12:49:45Z",
      cached: true,
    },
    {
      tool: "invest_get_candles",
      at: "2026-11-17T12:49:58Z",
      cached: false,
    },
    {
      tool: "invest_get_orderbook",
      at: "2026-11-17T12:50:00Z",
      cached: false,
    },
  ],
  warnings: [
    "Верхняя граница оценки: часть объёма может исполниться хуже VWAP.",
    "Торговый статус и риск-ставка получены из кэша: данные могут измениться до отправки.",
  ],
  anomalies: [],
  dividends: { checked: true, nearest: null },
};

export const checkWithAnomaly: CheckResponse = {
  ...checkFixture,
  anomalies: [
    {
      kind: "near_event",
      severity: "warning",
      message: "Событие по бумаге через 2 дн. — в пределах горизонта проверки.",
      actual: 2,
      threshold: 7,
      window: "7 календарных дней",
    },
  ],
};

export const checkWithDividend: CheckResponse = {
  ...checkFixture,
  dividends: {
    checked: true,
    nearest: {
      lastBuyDate: "2026-12-08",
      recordDate: "2026-12-09",
      paymentDate: "2026-12-23",
      declaredDate: "2026-11-21",
      amountPerShare: "535.00",
      currency: "rub",
      yieldPercent: "5.12",
      regularity: "Annual",
      daysToLastBuy: 10,
      daysToRecord: 11,
      daysToPayment: 25,
      estimated: false,
    },
  },
};

export function makeFlag(id: Flag["id"], severity: Flag["severity"], values: Flag["values"], estimated = false): Flag {
  return { id, severity, values, message: null, sources: [], estimated };
}

export const hintScenarioBase: CheckResponse = {
  contractVersion: 1,
  requestId: "hint-normal",
  latencyMs: 412,
  snapshotAt: "2026-11-17T09:30:00Z",
  instrument: {
    ticker: "SBER",
    classCode: "TQBR",
    instrumentUid: "uid-1",
    lotSize: 10,
    tickSize: "0.01",
    priceCurrency: "rub",
  },
  order: { direction: "buy", quantity: 100, orderType: "limit", price: "300.20" },
  book: {
    bestBid: "300.05",
    bestAsk: "300.15",
    mid: "300.1",
    spreadBps: 3.33,
    bidLevels: 2,
    askLevels: 2,
    limitUp: null,
    limitDown: null,
    estimated: false,
  },
  execution: {
    orderValueRub: "300200.00",
    orderValueEstimated: false,
    asIs: {
      vwap: "300.175",
      slippageBps: 2.5,
      worstPrice: "300.2",
      filledLots: 100,
      coverage: 1,
      impactExtraBps: 0,
      impactExtraRangeBps: null,
      estimated: false,
      status: "full",
      remainingLots: 0,
    },
    is: {
      totalBps: 2.51,
      delayBps: 1.67,
      impactBps: 0.83,
      opportunityBps: 0,
      feesBps: 0.01,
      timingBps: 0,
      totalRub: "75.45",
    },
  },
  alternative: {
    price: "300.05",
    expectedFillProbability: 0.55,
    expectedCostBps: -0.89,
    deltaVsAsIsBps: 3.39,
    horizonMinutes: 5,
    gridSize: 11,
    estimated: true,
    queueAheadLots: 40,
    volumeToPriceLots: 0,
    depthTruncated: false,
  },
  thresholds: {
    shareWarning: 25,
    shareInfo: 15,
    sectorWarning: 50,
    sectorInfo: 30,
    marginWarning: 1.5,
    marginInfo: 2,
    slippageInfo: 3,
    slippageWarning: 10,
    costsInfo: 10,
    costsWarning: 30,
    eventHorizonDays: 5,
  },
  flags: [
    makeFlag("slippage", "ok", { slippageBps: 2.4991669443518827 }),
    makeFlag("concentration", "ok", { shareAfter: 8.4, sectorAfter: 12.6 }, true),
    makeFlag("margin", "ok", {
      sufficiency: 3.2,
      marginRub: 60020,
      levelAfter: 5,
      levelEstimated: 1,
      distanceToCallRub: 240000,
      distanceToCallShare: 0.8,
    }),
    makeFlag("costs", "ok", { totalBps: 2.514161946017994, feesBps: 0.014995001666111295, slippageBps: 2.4991669443518827 }),
    makeFlag("eligibility", "ok", { statusNormal: 1, orderTypeAvailable: 1, apiTradingAvailable: 1 }),
  ],
  sources: [],
  warnings: [],
  anomalies: [],
  dividends: { checked: true, nearest: null },
};
