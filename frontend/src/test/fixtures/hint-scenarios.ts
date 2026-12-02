import { type CheckResponse, type Flag, type InvestigationResponse, type NarrativeResponse } from "@/api/types";
import { hintScenarioBase } from "./check";

export type HintScenarioName = "normal" | "threshold" | "critical" | "degraded" | "sandbox";

export interface HintScenario {
  check: CheckResponse;
  narrative: NarrativeResponse;
  investigation: InvestigationResponse | null;
}

function narrative(text: string, degraded = false, reason: string | null = null): NarrativeResponse {
  return { contractVersion: 1, requestId: "narrative-1", text, degraded, reason, sources: [] };
}

function patchFlag(check: CheckResponse, id: Flag["id"], patch: Partial<Flag>): void {
  check.flags = check.flags.map((flag) => flag.id === id ? { ...flag, ...patch } : flag);
}

function thresholdCheck(): CheckResponse {
  const check = structuredClone(hintScenarioBase);
  check.requestId = "hint-threshold";
  check.order.price = "300.60";
  check.execution.orderValueRub = "300600.00";
  check.execution.asIs = { ...check.execution.asIs, vwap: "300.286", slippageBps: 6.2, worstPrice: "300.32" };
  check.execution.is = { ...check.execution.is, totalBps: 6.21, impactBps: 4.53, totalRub: "186.45" };
  patchFlag(check, "slippage", { severity: "info", values: { slippageBps: 6.197934021992669 } });
  patchFlag(check, "concentration", { severity: "warning", values: { shareAfter: 27.4, sectorAfter: 38.6 } });
  patchFlag(check, "margin", {
    severity: "info",
    values: {
      sufficiency: 1.8,
      marginRub: 90030,
      levelAfter: 1.35,
      levelEstimated: 1,
      distanceToCallRub: 42000,
      distanceToCallShare: 0.14,
    },
  });
  patchFlag(check, "costs", { values: { totalBps: 6.21292902365878, feesBps: 0.014995001666111295, slippageBps: 6.197934021992669 } });
  check.anomalies = [{
    kind: "concentration",
    severity: "warning",
    message: "Заявка переводит долю бумаги через порог: было 8.4%, станет 27.4% при пороге 25%.",
    actual: 27.4,
    threshold: 25,
    window: "портфель после исполнения",
  }];
  check.dividends = {
    checked: true,
    nearest: {
      lastBuyDate: "2026-12-07",
      recordDate: "2026-12-08",
      paymentDate: "2026-12-22",
      declaredDate: "2026-11-10",
      amountPerShare: "34.50",
      currency: "rub",
      yieldPercent: "9.05",
      regularity: "annual",
      daysToLastBuy: 20,
      daysToRecord: 21,
      daysToPayment: 35,
      estimated: false,
    },
  };
  return check;
}

function criticalCheck(): CheckResponse {
  const check = structuredClone(hintScenarioBase);
  check.requestId = "hint-critical";
  check.order.price = "305.00";
  check.execution.orderValueRub = "305000.00";
  check.execution.asIs = {
    ...check.execution.asIs,
    vwap: "301.1125",
    slippageBps: 33.74,
    worstPrice: "301.2",
    filledLots: 60,
    coverage: 0.6,
    estimated: true,
    status: "partial",
    remainingLots: 40,
  };
  check.execution.is = { ...check.execution.is, totalBps: 33.75, impactBps: 32.07, totalRub: "1012.95" };
  patchFlag(check, "slippage", { severity: "warning", values: { slippageBps: 33.73875374875042 } });
  patchFlag(check, "concentration", { severity: "warning", values: { shareAfter: 54.2, sectorAfter: 61.8 } });
  patchFlag(check, "margin", {
    severity: "warning",
    values: {
      sufficiency: 1.1761938367442955,
      marginRub: 150050,
      levelAfter: 0,
      levelEstimated: 1,
      distanceToCallRub: -18000,
      distanceToCallShare: -0.06,
      missingFundsRub: 18000,
    },
    estimated: true,
  });
  patchFlag(check, "costs", { severity: "warning", values: { totalBps: 33.75374875041653, feesBps: 0.014995001666111295, slippageBps: 33.73875374875042 } });
  check.warnings = ["Лимит исполняется частично: 60 из 100 лотов. Остаток останется в заявке."];
  check.anomalies = [
    {
      kind: "concentration",
      severity: "critical",
      message: "Заявка переводит долю бумаги через порог: было 8.4%, станет 54.2% при пороге 25%.",
      actual: 54.2,
      threshold: 25,
      window: "портфель после исполнения",
    },
    {
      kind: "price_move",
      severity: "warning",
      message: "Цена ушла вниз на 42.5 б.п. за 5 минут.",
      actual: -42.5,
      threshold: 20,
      window: "5 минут",
    },
  ];
  return check;
}

function sandboxCheck(): CheckResponse {
  const check = structuredClone(hintScenarioBase);
  check.requestId = "hint-sandbox";
  patchFlag(check, "margin", {
    severity: "ok",
    values: { marginRub: 60020, thresholdNotSet: 1 },
    estimated: true,
  });
  return check;
}

function investigation(critical = false, degraded = false): InvestigationResponse {
  return {
    contractVersion: 1,
    requestId: critical ? "investigation-critical" : "investigation-threshold",
    anomalies: [],
    facts: [{
      tool: "invest_get_portfolio",
      at: "2026-11-17T09:31:00Z",
      arguments: {},
      summary: "портфель: позиций 4",
    }],
    text: degraded
      ? "Проверено: портфель: позиций 4. Причина не установлена."
      : critical
        ? "Ограниченный видимый объём вынуждает заявку пройти несколько ценовых уровней, а размер позиции усиливает концентрацию."
        : "Изменение доли совпадает с исполнением этой заявки: расчёт сравнивает позицию до сделки с объёмом покупки.",
    degraded,
    reason: degraded ? "numbers" : null,
    sources: [{ tool: "invest_get_portfolio", at: "2026-11-17T09:31:00Z", cached: false, error: false }],
  };
}

const threshold = thresholdCheck();
const critical = criticalCheck();
const degraded = thresholdCheck();

export const hintScenarios: Record<HintScenarioName, HintScenario> = {
  normal: {
    check: structuredClone(hintScenarioBase),
    narrative: narrative("Вся заявка закрывается по видимому объёму стакана. Издержки не выходят за проверяемые пороги, а доля бумаги и обеспечение остаются в норме."),
    investigation: null,
  },
  threshold: {
    check: threshold,
    narrative: narrative("Заявка исполняется полностью, но средняя цена уходит дальше от середины стакана. После сделки доля бумаги преодолевает проверяемый порог, а запас обеспечения приближается к нему."),
    investigation: investigation(),
  },
  critical: {
    check: critical,
    narrative: narrative("Видимого объёма по заданному лимиту хватает только на часть заявки, остаток останется в очереди. Одновременно растут издержки и доля бумаги в портфеле, а запас обеспечения опускается ниже проверяемого порога."),
    investigation: investigation(true),
  },
  degraded: {
    check: degraded,
    narrative: narrative("Заявка: покупка 100 лотов SBER. Издержки исполнения как есть: 6.21 б.п. Альтернативная цена 300.05. Это расчёт на момент проверки, без оценки будущего.", true, "model:TimeoutError"),
    investigation: investigation(false, true),
  },
  sandbox: {
    check: sandboxCheck(),
    narrative: narrative("Заявка закрывается по видимому объёму стакана, издержки не выходят за проверяемые пороги. Запас обеспечения на этом счёте не рассчитывается: порог требования о внесении средств брокером не задан."),
    investigation: null,
  },
};
