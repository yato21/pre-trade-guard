import { type CheckResponse } from "@/api/types";

/**
 * View-модель шапки заявки: собирает тикер, цену и размер лота из ответа проверки.
 * Живёт в фиче `order`, потому что нужна только её шапке (ADR-0029); данные о самом
 * инструменте придут из `/v1/instruments` в C-024.
 */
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
