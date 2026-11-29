const SNAPSHOT_FORMATTER = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

export function formatSnapshot(snapshotAt: string): string {
  const date = new Date(snapshotAt);
  if (Number.isNaN(date.getTime())) {
    return snapshotAt;
  }
  return SNAPSHOT_FORMATTER.format(date);
}

export function formatLots(quantity: number): string {
  const absolute = Math.abs(quantity);
  const lastDigit = absolute % 10;
  const lastTwoDigits = absolute % 100;
  if (lastDigit === 1 && lastTwoDigits !== 11) {
    return `${quantity} лот`;
  }
  if (lastDigit >= 2 && lastDigit <= 4 && (lastTwoDigits < 12 || lastTwoDigits > 14)) {
    return `${quantity} лота`;
  }
  return `${quantity} лотов`;
}

const PERCENT = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

export function formatCoverage(coverage: number): string {
  return `${PERCENT.format(coverage * 100)} %`;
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
  return `${PERCENT.format(value)} %`;
}

export function formatNumber(value: number): string {
  return String(value);
}

export function formatFlagValue(name: string, value: unknown): string {
  if (typeof value === "number" && (name.endsWith("Available") || name === "statusNormal")) {
    return value ? "да" : "нет";
  }
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return String(value);
  }
  const magnitude = Math.abs(value);
  if (magnitude === 0) {
    return "0";
  }
  if (magnitude >= 1000) {
    return new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(value);
  }
  return magnitude >= 1 ? value.toFixed(2) : value.toFixed(4);
}

export function currencyUnit(currency: string): string {
  return currency.toLowerCase() === "rub" ? "₽" : currency;
}
