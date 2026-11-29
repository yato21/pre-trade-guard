import type { CheckRequest, Direction, OrderType } from "../api/types";

export interface OrderFormValue {
  ticker: string;
  classCode: string;
  accountId: string;
  direction: Direction;
  orderType: OrderType;
  quantity: number | "";
  price: string;
}

export interface TickerOption {
  ticker: string;
  classCode: string;
}

export const TICKERS: readonly TickerOption[] = [
  { ticker: "RNFT", classCode: "TQBR" },
  { ticker: "SBER", classCode: "TQBR" },
  { ticker: "GAZP", classCode: "TQBR" },
];

export const DEFAULT_FORM: OrderFormValue = {
  ticker: "RNFT",
  classCode: "TQBR",
  accountId: "",
  direction: "buy",
  orderType: "market",
  quantity: 10,
  price: "",
};

export const DIRECTION_OPTIONS: { value: Direction; label: string }[] = [
  { value: "buy", label: "Купить" },
  { value: "sell", label: "Продать" },
];

export const ORDER_TYPE_OPTIONS: { value: OrderType; label: string }[] = [
  { value: "limit", label: "Лимитная" },
  { value: "market", label: "Рыночная" },
  { value: "bestprice", label: "Лучшая цена" },
];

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

export function classCodeFor(ticker: string): string | undefined {
  const normalized = ticker.trim().toUpperCase();
  return TICKERS.find((item) => item.ticker === normalized)?.classCode;
}

/** Ввод количества: пустая строка — «ещё не введено», а не ноль. */
export function parseQuantity(raw: string): number | "" {
  if (raw.trim() === "") {
    return "";
  }
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : "";
}

export function validateForm(form: OrderFormValue): Partial<Record<keyof OrderFormValue, string>> {
  const errors: Partial<Record<keyof OrderFormValue, string>> = {};
  if (!form.ticker.trim()) {
    errors.ticker = "Укажите тикер.";
  }
  if (!form.accountId) {
    errors.accountId = "Выберите счёт.";
  }
  if (form.quantity === "" || !Number.isInteger(Number(form.quantity)) || Number(form.quantity) < 1) {
    errors.quantity = "Количество — целое число лотов, не меньше одного.";
  }
  if (form.orderType === "limit") {
    const price = form.price.trim().replace(",", ".");
    if (!price) {
      errors.price = "Укажите цену лимитной заявки.";
    } else if (!/^\d+(\.\d{1,4})?$/.test(price) || Number(price) <= 0) {
      errors.price = "Цена — положительное число, не больше четырёх знаков.";
    }
  }
  return errors;
}

export function buildCheckRequest(form: OrderFormValue): CheckRequest {
  const ticker = form.ticker.trim().toUpperCase();
  const request: CheckRequest = {
    accountId: form.accountId,
    instrument: { ticker, classCode: classCodeFor(ticker) ?? form.classCode.trim().toUpperCase() },
    direction: form.direction,
    quantity: Number(form.quantity),
    orderType: form.orderType,
  };
  if (form.orderType === "limit") {
    request.price = form.price.trim().replace(",", ".");
  }
  return request;
}
