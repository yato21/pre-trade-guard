import { useId } from "react";
import type { ChangeEvent, ReactElement } from "react";

import "./OrderForm.css";

export interface OrderFormValue {
  ticker: string;
  classCode: string;
  accountId: string;
  direction: "buy" | "sell";
  orderType: "limit" | "market" | "bestprice";
  quantity: number | "";
  price: string;
}

export interface OrderFormProps {
  value: OrderFormValue;
  accounts: { id: string; name: string }[];
  errors: Partial<Record<keyof OrderFormValue, string>>;
  disabled?: boolean;
  onChange: (patch: Partial<OrderFormValue>) => void;
  onCheck: () => void;
}

const TQBR_TICKERS = ["RNFT", "SBER", "GAZP"] as const;

const TICKER_CLASS_CODES: Record<string, string> = {
  RNFT: "TQBR",
  SBER: "TQBR",
  GAZP: "TQBR",
};

function parseQuantity(raw: string): number | "" {
  if (raw.trim() === "") {
    return "";
  }
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : "";
}

function parsePrice(price: string): number | null {
  const normalized = price.trim().replace(",", ".");
  if (normalized === "") {
    return null;
  }
  const parsed = Number(normalized);
  return Number.isFinite(parsed) ? parsed : null;
}

export default function OrderForm({
  value,
  accounts,
  errors,
  disabled = false,
  onChange,
  onCheck,
}: OrderFormProps): ReactElement {
  const baseId = useId();
  const tickerId = `${baseId}-ticker`;
  const tickerListId = `${baseId}-tickers`;
  const tickerErrorId = `${baseId}-ticker-error`;
  const accountId = `${baseId}-account`;
  const accountErrorId = `${baseId}-account-error`;
  const directionErrorId = `${baseId}-direction-error`;
  const orderTypeErrorId = `${baseId}-order-type-error`;
  const quantityId = `${baseId}-quantity`;
  const quantityErrorId = `${baseId}-quantity-error`;
  const estimateId = `${baseId}-estimate`;
  const priceId = `${baseId}-price`;
  const priceHintId = `${baseId}-price-hint`;
  const priceErrorId = `${baseId}-price-error`;

  const quantityIsValid =
    value.quantity !== "" &&
    Number.isFinite(value.quantity) &&
    Number.isInteger(value.quantity) &&
    value.quantity >= 1;
  const priceAmount = parsePrice(value.price);
  const estimate =
    value.orderType === "limit" &&
    value.quantity !== "" &&
    Number.isFinite(value.quantity) &&
    priceAmount !== null
      ? Math.round(priceAmount * value.quantity)
      : null;
  const canCheck =
    !disabled &&
    value.ticker.trim() !== "" &&
    value.accountId.trim() !== "" &&
    quantityIsValid &&
    (value.orderType !== "limit" || value.price.trim() !== "");

  const quantityDescribedBy =
    [
      errors.quantity ? quantityErrorId : "",
      estimate !== null ? estimateId : "",
    ]
      .filter((id) => id !== "")
      .join(" ") || undefined;
  const priceDescribedBy =
    [priceHintId, errors.price ? priceErrorId : ""]
      .filter((id) => id !== "")
      .join(" ") || undefined;

  function handleTickerChange(event: ChangeEvent<HTMLInputElement>) {
    const ticker = event.target.value;
    const classCode = TICKER_CLASS_CODES[ticker.trim().toUpperCase()];
    onChange(classCode === undefined ? { ticker } : { ticker, classCode });
  }

  function handleAccountChange(event: ChangeEvent<HTMLSelectElement>) {
    onChange({ accountId: event.target.value });
  }

  function handleDirectionChange(direction: OrderFormValue["direction"]) {
    if (direction === value.direction) {
      return;
    }
    onChange({ direction, price: "" });
  }

  function handleOrderTypeChange(orderType: OrderFormValue["orderType"]) {
    if (orderType === value.orderType) {
      return;
    }
    if (orderType === "limit") {
      onChange({ orderType });
      return;
    }
    onChange({ orderType, price: "" });
  }

  function handleQuantityChange(event: ChangeEvent<HTMLInputElement>) {
    onChange({ quantity: parseQuantity(event.target.value) });
  }

  function handlePriceChange(event: ChangeEvent<HTMLInputElement>) {
    onChange({ price: event.target.value });
  }

  return (
    <form className="order-form" noValidate aria-label="Заявка">
      <div className="order-form__field">
        <label className="order-form__label" htmlFor={tickerId}>
          Тикер
        </label>
        <input
          id={tickerId}
          className="order-form__control"
          type="text"
          value={value.ticker}
          onChange={handleTickerChange}
          list={tickerListId}
          autoComplete="off"
          spellCheck={false}
          disabled={disabled}
          aria-invalid={errors.ticker ? "true" : undefined}
          aria-describedby={errors.ticker ? tickerErrorId : undefined}
        />
        <datalist id={tickerListId}>
          {TQBR_TICKERS.map((ticker) => (
            <option key={ticker} value={ticker} label="TQBR" />
          ))}
        </datalist>
        {errors.ticker ? (
          <p className="order-form__error" id={tickerErrorId} role="alert">
            {errors.ticker}
          </p>
        ) : null}
      </div>

      <div className="order-form__field">
        <label className="order-form__label" htmlFor={accountId}>
          Счёт
        </label>
        <select
          id={accountId}
          className="order-form__control"
          value={value.accountId}
          onChange={handleAccountChange}
          disabled={disabled}
          aria-invalid={errors.accountId ? "true" : undefined}
          aria-describedby={errors.accountId ? accountErrorId : undefined}
        >
          {accounts.length === 0 ? (
            <option value="" disabled>
              Счёт не загружен
            </option>
          ) : value.accountId === "" ? (
            <option value="" disabled>
              Выберите счёт
            </option>
          ) : null}
          {accounts.map((account) => (
            <option key={account.id} value={account.id}>
              {account.name}
            </option>
          ))}
        </select>
        {errors.accountId ? (
          <p className="order-form__error" id={accountErrorId} role="alert">
            {errors.accountId}
          </p>
        ) : null}
      </div>

      <div className="order-form__field">
        <span className="order-form__label">Направление</span>
        <div
          className="order-form__segmented"
          role="group"
          aria-label="Направление"
          aria-describedby={errors.direction ? directionErrorId : undefined}
        >
          <button
            type="button"
            className="order-form__segment"
            aria-pressed={value.direction === "buy"}
            onClick={() => handleDirectionChange("buy")}
            disabled={disabled}
          >
            Купить
          </button>
          <button
            type="button"
            className="order-form__segment"
            aria-pressed={value.direction === "sell"}
            onClick={() => handleDirectionChange("sell")}
            disabled={disabled}
          >
            Продать
          </button>
        </div>
        {errors.direction ? (
          <p className="order-form__error" id={directionErrorId} role="alert">
            {errors.direction}
          </p>
        ) : null}
      </div>

      <div className="order-form__field">
        <span className="order-form__label">Тип заявки</span>
        <div
          className="order-form__segmented"
          role="group"
          aria-label="Тип заявки"
          aria-describedby={errors.orderType ? orderTypeErrorId : undefined}
        >
          <button
            type="button"
            className="order-form__segment"
            aria-pressed={value.orderType === "limit"}
            onClick={() => handleOrderTypeChange("limit")}
            disabled={disabled}
          >
            Лимитная
          </button>
          <button
            type="button"
            className="order-form__segment"
            aria-pressed={value.orderType === "market"}
            onClick={() => handleOrderTypeChange("market")}
            disabled={disabled}
          >
            Рыночная
          </button>
          <button
            type="button"
            className="order-form__segment"
            aria-pressed={value.orderType === "bestprice"}
            onClick={() => handleOrderTypeChange("bestprice")}
            disabled={disabled}
          >
            Лучшая цена
          </button>
        </div>
        {errors.orderType ? (
          <p className="order-form__error" id={orderTypeErrorId} role="alert">
            {errors.orderType}
          </p>
        ) : null}
      </div>

      <div className="order-form__field">
        <label className="order-form__label" htmlFor={quantityId}>
          Количество лотов
        </label>
        <input
          id={quantityId}
          className="order-form__control num"
          type="number"
          min={1}
          step={1}
          inputMode="numeric"
          value={value.quantity}
          onChange={handleQuantityChange}
          disabled={disabled}
          aria-invalid={errors.quantity ? "true" : undefined}
          aria-describedby={quantityDescribedBy}
        />
        {errors.quantity ? (
          <p className="order-form__error" id={quantityErrorId} role="alert">
            {errors.quantity}
          </p>
        ) : null}
        {estimate !== null ? (
          <p className="order-form__estimate" id={estimateId}>
            <span className="order-form__estimate-value">≈ {estimate} ₽</span>{" "}
            <span>оценка по цене заявки</span>
          </p>
        ) : null}
      </div>

      {value.orderType === "limit" ? (
        <div className="order-form__field">
          <label className="order-form__label" htmlFor={priceId}>
            Цена
          </label>
          <input
            id={priceId}
            className="order-form__control num"
            type="text"
            inputMode="decimal"
            value={value.price}
            onChange={handlePriceChange}
            autoComplete="off"
            disabled={disabled}
            aria-invalid={errors.price ? "true" : undefined}
            aria-describedby={priceDescribedBy}
          />
          <p className="order-form__hint" id={priceHintId}>
            Шаг цены и коридор подставит проверка
          </p>
          {errors.price ? (
            <p className="order-form__error" id={priceErrorId} role="alert">
              {errors.price}
            </p>
          ) : null}
        </div>
      ) : null}

      <button
        type="button"
        className="order-form__submit"
        onClick={onCheck}
        disabled={!canCheck}
      >
        Проверить
      </button>
    </form>
  );
}
