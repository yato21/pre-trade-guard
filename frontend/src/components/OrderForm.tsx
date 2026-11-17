import { useId } from "react";
import type { ChangeEvent, ReactElement } from "react";

import {
  DIRECTION_OPTIONS,
  ORDER_TYPE_OPTIONS,
  TICKERS,
  classCodeFor,
  type OrderFormValue,
} from "../domain/order";
import Button from "./ui/Button";
import Combobox from "./ui/Combobox";
import Field from "./ui/Field";
import SegmentedControl from "./ui/SegmentedControl";
import Select from "./ui/Select";
import TextInput from "./ui/TextInput";
import "./OrderForm.css";

export type { OrderFormValue };

export interface OrderFormProps {
  value: OrderFormValue;
  accounts: { id: string; name: string }[];
  errors: Partial<Record<keyof OrderFormValue, string>>;
  disabled?: boolean;
  onChange: (patch: Partial<OrderFormValue>) => void;
  onCheck: () => void;
}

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
    [errors.quantity ? quantityErrorId : "", estimate !== null ? estimateId : ""]
      .filter((id) => id !== "")
      .join(" ") || undefined;
  const priceDescribedBy =
    [priceHintId, errors.price ? priceErrorId : ""]
      .filter((id) => id !== "")
      .join(" ") || undefined;

  function handleTickerChange(ticker: string) {
    const classCode = classCodeFor(ticker);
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
      <Field label="Тикер" htmlFor={tickerId} error={errors.ticker} errorId={tickerErrorId}>
        <Combobox
          id={tickerId}
          value={value.ticker}
          options={TICKERS.map((item) => ({ value: item.ticker, hint: item.classCode }))}
          onChange={handleTickerChange}
          disabled={disabled}
          invalid={Boolean(errors.ticker)}
          describedBy={errors.ticker ? tickerErrorId : undefined}
        />
      </Field>

      <Field label="Счёт" htmlFor={accountId} error={errors.accountId} errorId={accountErrorId}>
        <Select
          id={accountId}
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
        </Select>
      </Field>

      <Field label="Направление" error={errors.direction} errorId={directionErrorId}>
        <SegmentedControl
          label="Направление"
          value={value.direction}
          options={DIRECTION_OPTIONS}
          onChange={handleDirectionChange}
          disabled={disabled}
          describedBy={errors.direction ? directionErrorId : undefined}
        />
      </Field>

      <Field label="Тип заявки" error={errors.orderType} errorId={orderTypeErrorId}>
        <SegmentedControl
          label="Тип заявки"
          value={value.orderType}
          options={ORDER_TYPE_OPTIONS}
          onChange={handleOrderTypeChange}
          disabled={disabled}
          describedBy={errors.orderType ? orderTypeErrorId : undefined}
        />
      </Field>

      <Field label="Количество лотов" htmlFor={quantityId} error={errors.quantity} errorId={quantityErrorId}>
        <TextInput
          id={quantityId}
          className="num"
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
        {estimate !== null ? (
          <p className="order-form__estimate" id={estimateId}>
            <span className="order-form__estimate-value">≈ {estimate} ₽</span>{" "}
            <span>оценка по цене заявки</span>
          </p>
        ) : null}
      </Field>

      {value.orderType === "limit" ? (
        <Field label="Цена" htmlFor={priceId} hint="Шаг цены и коридор подставит проверка" hintId={priceHintId} error={errors.price} errorId={priceErrorId}>
          <TextInput
            id={priceId}
            className="num"
            type="text"
            inputMode="decimal"
            value={value.price}
            onChange={handlePriceChange}
            autoComplete="off"
            disabled={disabled}
            aria-invalid={errors.price ? "true" : undefined}
            aria-describedby={priceDescribedBy}
          />
        </Field>
      ) : null}

      <Button block onClick={onCheck} disabled={!canCheck}>
        Проверить
      </Button>
    </form>
  );
}
