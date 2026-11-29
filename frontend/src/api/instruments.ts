/**
 * Список бумаг на клиенте — заглушка до C-024.
 *
 * Контракт списка бумаг пока не отдаёт: `GET /v1/instruments` появится в C-024
 * вместе с выбором бумаги. Пока список зашит, но живёт в слое `api`, а не в
 * `domain`: это источник данных, и когда придёт эндпоинт, здесь появится запрос,
 * а домен и экран не изменятся (ADR-0029).
 */

export interface TickerOption {
  ticker: string;
  classCode: string;
}

export const TICKERS: readonly TickerOption[] = [
  { ticker: "RNFT", classCode: "TQBR" },
  { ticker: "SBER", classCode: "TQBR" },
  { ticker: "GAZP", classCode: "TQBR" },
];

/** Бумага по умолчанию: с неё начинается пустая форма. */
export const DEFAULT_TICKER = "RNFT";

export function classCodeFor(ticker: string): string | undefined {
  const normalized = ticker.trim().toUpperCase();
  return TICKERS.find((item) => item.ticker === normalized)?.classCode;
}
