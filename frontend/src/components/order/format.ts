const RUB = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });
const MONEY = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const BPS = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Рубли без копеек: издержки в карточке и строке. */
export function rub(value: number | string): string {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? `${RUB.format(parsed)} \u20bd` : String(value);
}

/** Цена с копейками: шапка и поле лимита. */
export function price(value: number | string): string {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? MONEY.format(parsed) : String(value);
}

/** Базисные пункты: «5,20 б.п.» — два знака, как в их карточке. */
export function bps(value: number): string {
  return `${BPS.format(value)} б.п.`;
}

export function currencySign(currency: string): string {
  return currency.toLowerCase() === "rub" ? "\u20bd" : currency.toUpperCase();
}

const PERCENT_INT = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });

/**
 * Проценты исполнения для живой строки: целые и округление вниз — лучше
 * показать меньше, чем пообещать полноту, которой нет.
 */
export function formatCoverageShort(coverage: number): string {
  return `${PERCENT_INT.format(Math.floor(coverage * 100))} %`;
}

/** Проценты, которые уже пришли в процентах: 18.4 → «18,4 %». */
export function formatPercentValue(value: number): string {
  return `${new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(value)} %`;
}
