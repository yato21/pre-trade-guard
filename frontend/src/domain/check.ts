import { type Flag, type Severity } from "@/api/types";

export const FLAG_ORDER: readonly Flag["id"][] = [
  "slippage",
  "concentration",
  "margin",
  "costs",
  "eligibility",
];

export const FLAG_TITLES: Record<Flag["id"], string> = {
  slippage: "Проскальзывание",
  concentration: "Концентрация",
  margin: "Запас под ГО",
  costs: "Затраты и события",
  eligibility: "Право на сделку",
};

export const SEVERITY: Record<Severity, { label: string; icon: string }> = {
  ok: { label: "ок", icon: "✓" },
  info: { label: "к сведению", icon: "i" },
  warning: { label: "внимание", icon: "!" },
};

export const FLAG_VALUE_LABELS: Record<string, string> = {
  slippageBps: "Проскальзывание, б.п.",
  shareAfter: "Доля после, %",
  sufficiency: "Достаточность, ×",
  marginRub: "Запас, ₽",
  totalBps: "Итого, б.п.",
  feesBps: "Комиссии, б.п.",
  impactBps: "Влияние, б.п.",
  delayBps: "Задержка, б.п.",
  opportunityBps: "Упущенная часть, б.п.",
  statusNormal: "Торговый статус",
  orderTypeAvailable: "Тип заявки доступен",
  apiTradingAvailable: "API-торговля доступна",
};

export function humanizeKey(name: string): string {
  return FLAG_VALUE_LABELS[name] ?? name.replace(/([a-z])([A-Z])/g, "$1 $2");
}
