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
