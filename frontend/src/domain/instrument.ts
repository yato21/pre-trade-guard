import type { CheckResponse } from "../api/types";

/**
 * Фирменный цвет бумаги для шапки. Контракт его не отдаёт, поэтому это
 * оформление демо, а не данные: значения сняты с их списка бумаг (ADR-0027).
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

export interface InstrumentView {
  ticker: string;
  /** Имя бумаги: контракт его не отдаёт, до C-024 показываем тикер. */
  name: string;
  price: string | null;
  currency: string;
  lotSize: number | null;
}

export function instrumentView(ticker: string, check: CheckResponse | null): InstrumentView {
  return {
    ticker: check?.instrument.ticker ?? ticker,
    name: check?.instrument.ticker ?? ticker,
    price: check?.book.mid ?? null,
    currency: check?.instrument.priceCurrency ?? "rub",
    lotSize: check?.instrument.lotSize ?? null,
  };
}
