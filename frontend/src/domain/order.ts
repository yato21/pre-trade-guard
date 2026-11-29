import { type CheckRequest, type Direction, type OrderType } from "@/api/types";

/**
 * Домен заявки: типы формы и чистые правила — валидация, разбор количества,
 * сборка запроса. Никаких подписей для экрана (они в `@/lib/labels`) и никаких
 * зашитых списков бумаг: бумагу и её класс клиент выбирает в каталоге C-024, а
 * форма лишь несёт результат выбора (ADR-0029, ADR-0030).
 */

export interface OrderFormValue {
  ticker: string;
  classCode: string;
  accountId: string;
  direction: Direction;
  orderType: OrderType;
  quantity: number | "";
  price: string;
}

export const DEFAULT_FORM: OrderFormValue = {
  // Бумага не выбрана за клиента: её выбирают в каталоге, до тех пор формы нет.
  ticker: "",
  classCode: "",
  accountId: "",
  direction: "buy",
  orderType: "market",
  quantity: 10,
  price: "",
};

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
    errors.ticker = "Выберите бумагу.";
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
    // Класс бумаги — из карточки выбранной бумаги: угадывать его по тикеру больше нечем.
    instrument: { ticker, classCode: form.classCode.trim().toUpperCase() },
    direction: form.direction,
    quantity: Number(form.quantity),
    orderType: form.orderType,
  };
  if (form.orderType === "limit") {
    request.price = form.price.trim().replace(",", ".");
  }
  return request;
}
