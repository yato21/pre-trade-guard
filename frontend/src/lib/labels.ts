import { type Direction, type InstrumentKind, type OrderType } from "@/api/types";

/**
 * Подписи и варианты выбора для интерфейса — в одном месте (ADR-0029).
 *
 * Раньше это лежало в `domain/order.ts` вперемешку с типами, правилами
 * валидации и сборкой запроса: файл отвечал и за домен, и за текст на экране.
 * Тексты принадлежат интерфейсу, а не домену; когда появится второй язык,
 * этот файл становится словарём-каталогом (`locals/`) и его никуда не надо
 * искать — все строки уже здесь.
 */
export const DIRECTION_OPTIONS: { value: Direction; label: string }[] = [
  { value: "buy", label: "Купить" },
  { value: "sell", label: "Продать" },
];

export const ORDER_TYPE_OPTIONS: { value: OrderType; label: string }[] = [
  { value: "limit", label: "Лимитная" },
  { value: "market", label: "Рыночная" },
  { value: "bestprice", label: "Лучшая цена" },
];

/** Подписи направления в шапке карточки: «Покупка», а не «Купить». */
export const DIRECTION_LABELS: Record<Direction, string> = {
  buy: "Покупка",
  sell: "Продажа",
};

export const ORDER_TYPE_LABELS = Object.fromEntries(
  ORDER_TYPE_OPTIONS.map((option) => [option.value, option.label]),
) as Record<OrderType, string>;

export const ORDER_STATUS_LABELS: Record<string, string> = {
  EXECUTION_REPORT_STATUS_NEW: "принята",
  EXECUTION_REPORT_STATUS_FILL: "исполнена",
  EXECUTION_REPORT_STATUS_PARTIALLYFILL: "исполнена частично",
  EXECUTION_REPORT_STATUS_REJECTED: "отклонена",
  EXECUTION_REPORT_STATUS_CANCELLED: "отменена",
};

/** Тексты выбора бумаги: подписи живут в одном словаре, а не внутри компонента (ADR-0029). */
export const PICKER_PLACEHOLDER = "Выбрать бумагу";
export const PICKER_EMPTY_HINT = "Начните вводить тикер или название";
export const PICKER_LOADING = "Ищем бумагу...";
export const PICKER_UNAVAILABLE = "Каталог недоступен";
export const PICKER_TOO_OFTEN = "Слишком часто: повторите позже";

/** Отказ по бюджету с известным ожиданием: клиенту нужно понять, сколько ждать. */
export function pickerTooOftenWait(seconds: number): string {
  return `Слишком часто: подождите ${seconds} с`;
}

/** Сколько бумаг нашлось: текст для диктора — смена состояния списка должна быть слышна (C-024). */
export function pickerFound(count: number): string {
  const lastDigit = count % 10;
  const lastTwoDigits = count % 100;
  if (lastDigit === 1 && lastTwoDigits !== 11) {
    return `Найдено: ${count} бумага`;
  }
  if (lastDigit >= 2 && lastDigit <= 4 && (lastTwoDigits < 12 || lastTwoDigits > 14)) {
    return `Найдено: ${count} бумаги`;
  }
  return `Найдено: ${count} бумаг`;
}

/** Классы каталога в человеческом виде: «акция», а не `share`. */
export const INSTRUMENT_KIND_LABELS: Record<InstrumentKind, string> = {
  share: "акция",
  etf: "фонд",
  bond: "облигация",
};

export const PICKER_QUAL_MARK = "только для квала";
export const PICKER_WEEKEND_MARK = "выходные";
