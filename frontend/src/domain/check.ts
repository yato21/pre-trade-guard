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

/**
 * Подписи значений флагов. Состав ключей повторяет `backend/app/checks/flags.py`:
 * таблица-литералы (`slippageBps`, `sufficiency`, `totalBps`, `feesBps`, `noRate`) плюс
 * ключи, которые складываются в коде (`shareAfter`, `sectorAfter`, `marginRub`, `eventDays`,
 * `statusNormal`), C-031 (`levelAfter`, `levelEstimated`, `distanceToCallRub`,
 * `distanceToCallShare`, `missingFundsRub`, `thresholdNotSet`). Тест сверяет состав, поэтому
 * новый ключ бэкенда не появится в карточке сырым camelCase.
 */
export const FLAG_VALUE_LABELS: Record<string, string> = {
  slippageBps: "Проскальзывание, б.п.",
  shareAfter: "Доля после, %",
  sectorAfter: "Доля сектора после, %",
  sufficiency: "Достаточность, ×",
  marginRub: "Запас, ₽",
  totalBps: "Итого, б.п.",
  feesBps: "Комиссии, б.п.",
  noRate: "Ставка риска недоступна",
  eventDays: "Дней до события",
  statusNormal: "Торговый статус",
  // C-031: уровень в шкале брокера и требование о внесении средств
  levelAfter: "Уровень достаточности",
  levelEstimated: "Уровень достаточности — оценка",
  distanceToCallRub: "До требования, ₽",
  distanceToCallShare: "До требования, доля ликвидной части",
  missingFundsRub: "Требуется внести, ₽",
  thresholdNotSet: "Порог требования не задан",
};

export function humanizeKey(name: string): string {
  return FLAG_VALUE_LABELS[name] ?? name.replace(/([a-z])([A-Z])/g, "$1 $2");
}
