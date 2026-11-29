/**
 * Фирменные цвета бумаги и логотип-заглушка — оформление демо, не данные:
 * контракт их не отдаёт, значения сняты с их списка бумаг (ADR-0027).
 * Живут в `lib`, а не в `domain`: это оформление, и оно понадобится выбору
 * бумаги в C-024 (ADR-0029).
 */
const BRAND_COLORS: Record<string, readonly [string, string]> = {
  SBER: ["#123a04", "#061800"],
  GAZP: ["#0b2a5b", "#04142e"],
  LKOH: ["#3d1f00", "#1a0d00"],
  RNFT: ["#3a0a2a", "#180411"],
  AFLT: ["#0a2f45", "#04141f"],
  SIZ6: ["#2b1a4a", "#0d0820"],
};

const FALLBACK_BRAND: readonly [string, string] = ["#12233a", "#060d16"];

export function brandColors(ticker: string): readonly [string, string] {
  return BRAND_COLORS[ticker.trim().toUpperCase()] ?? FALLBACK_BRAND;
}

/** Логотип-заглушка: первые две буквы тикера, как в их списке бумаг. */
export function logoText(ticker: string): string {
  return ticker.trim().slice(0, 2).toUpperCase();
}
