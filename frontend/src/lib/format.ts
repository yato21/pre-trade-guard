/**
 * Форматирование значений для интерфейса — одно место на весь проект (ADR-0029).
 *
 * До этого форматтеры лежали в трёх файлах с одинаковым именем `format.ts`:
 * общие — в `lib`, форматтеры карточки — во внутренностях фичи `hint`,
 * форматтеры живой строки — во внутренностях `order`. Найти «как у нас
 * форматируется рубль» было нельзя, не открыв три файла. Теперь любая функция
 * форматирования живёт здесь, а фичи импортируют её как `@/lib/format`; ворота
 * структуры запрещают `format*.ts` внутри `components`.
 *
 * Поведение функций не менялось: числа карточки остаются с точкой («100.0%»),
 * это разметка C-023, её правка — отдельное изменение.
 */

const SNAPSHOT_FORMATTER = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

const RUB = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });
const MONEY = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const MONEY_COMPACT = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
const BPS = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const PERCENT_INT = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });

/** Дата и время снимка рынка: «29.11.2026, 14:03» — без одинокого переноса секунд. */
export function formatSnapshot(snapshotAt: string): string {
  const date = new Date(snapshotAt);
  if (Number.isNaN(date.getTime())) {
    return snapshotAt;
  }
  return SNAPSHOT_FORMATTER.format(date);
}

/**
 * Дата события из календаря: «08.12.2026». Разбирается по частям, а не через
 * `Date`: часовой пояс не должен сдвигать день. Нет значения — прочерк,
 * неполная дата остаётся как пришла.
 */
export function formatDate(value?: string | null): string {
  if (!value) {
    return "—";
  }
  const [year, month, day] = value.split("-");
  return year && month && day ? `${day}.${month}.${year}` : value;
}

/** Время факта расследования: «12:50»; неразбираемая дата — пустая строка. */
export function formatTime(at: string): string {
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return date.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

/**
 * Русское склонение по числу: 1 лот, 2 лота, 5 лотов, 11 лотов, 21 лот.
 * Одна формула на проект — лоты, дни и любые счётные подписи (иначе получалось «через 2 дней»).
 */
export function pluralRu(count: number, forms: readonly [string, string, string]): string {
  const absolute = Math.abs(Math.trunc(count));
  const lastDigit = absolute % 10;
  const lastTwoDigits = absolute % 100;
  if (lastDigit === 1 && lastTwoDigits !== 11) {
    return forms[0];
  }
  if (lastDigit >= 2 && lastDigit <= 4 && (lastTwoDigits < 12 || lastTwoDigits > 14)) {
    return forms[1];
  }
  return forms[2];
}

/** Лоты с правильным склонением: 1 лот, 2 лота, 5 лотов, 11 лотов, 21 лот. */
export function formatLots(quantity: number): string {
  return `${quantity} ${pluralRu(quantity, ["лот", "лота", "лотов"])}`;
}

/** Сколько дней до события словами: « (через 2 дня)», « (сегодня)», пусто если даты нет. */
export function formatDaysUntil(days: number | null | undefined): string {
  if (days === null || days === undefined) {
    return "";
  }
  if (days === 0) {
    return " (сегодня)";
  }
  return ` (через ${days} ${pluralRu(days, ["день", "дня", "дней"])})`;
}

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

/** Денежная сумма из ответа: до двух знаков без обязательных нулей, с готовой единицей валюты. */
export function money(value: number | string, unit = "₽"): string {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? `${MONEY_COMPACT.format(parsed)} ${unit}` : String(value);
}

/** Цена из ответа: два знака и единица валюты, без пересчёта значения. */
export function priceWithCurrency(value: number | string, unit = "₽"): string {
  return `${price(value)} ${unit}`;
}

/** Календарная дата без года для компактной строки риска: «08.12». */
export function formatShortDate(value?: string | null): string {
  if (!value) {
    return "—";
  }
  const [, month, day] = value.split("-");
  return month && day ? `${day}.${month}` : value;
}

/** Базисные пункты: «5,20 б.п.» — два знака, как в их карточке. */
export function bps(value: number): string {
  return `${BPS.format(value)} б.п.`;
}

/**
 * Валюта в карточке: «₽» или код как он пришёл. Секции карточки не трогают вид
 * кода, поэтому `currencyUnit` оставляет его как есть. Для цены заявки и суммы
 * дивиденда есть `currencySign`: там код приводится к верхнему регистру, чтобы
 * «USD» не читался как строчное слово.
 */
export function currencyUnit(currency: string): string {
  return currency.toLowerCase() === "rub" ? "₽" : currency;
}

/** Знак валюты для цены заявки: «₽» или код в верхнем регистре. */
export function currencySign(currency: string): string {
  return currency.toLowerCase() === "rub" ? "\u20bd" : currency.toUpperCase();
}

/** Покрытие стакана в карточке: «100.0%» — точка, разметка C-023. */
export function formatCoverage(coverage: number): string {
  return `${(coverage * 100).toFixed(1)}%`;
}

/**
 * Проценты исполнения для живой строки: целые и округление вниз — лучше
 * показать меньше, чем пообещать полноту, которой нет.
 */
export function formatCoverageShort(coverage: number): string {
  return `${PERCENT_INT.format(Math.floor(coverage * 100))} %`;
}

/** Отклонение цены от середины: «+0.42%» — знак плюса у неотрицательного числа. */
export function formatSignedPercent(value: number): string {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

/** Проценты, которые уже пришли в процентах: 18.4 → «18,4 %». */
export function formatPercentValue(value: number): string {
  return `${new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }).format(value)} %`;
}

export function formatNumber(value: number): string {
  return String(value);
}

/** Значения флагов: булевы — «да»/«нет», числа — с двумя или четырьмя знаками. */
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
