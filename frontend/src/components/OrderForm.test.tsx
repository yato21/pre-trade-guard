import { useState } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import OrderForm, { type OrderFormProps, type OrderFormValue } from "./OrderForm";

const ACCOUNTS = [
  { id: "acc-1", name: "Брокерский счёт" },
  { id: "acc-2", name: "ИИС" },
];

const BASE_VALUE: OrderFormValue = {
  ticker: "RNFT",
  classCode: "TQBR",
  accountId: "acc-1",
  direction: "buy",
  orderType: "limit",
  quantity: "",
  price: "",
};

interface RenderFormOptions {
  value?: Partial<OrderFormValue>;
  accounts?: OrderFormProps["accounts"];
  errors?: OrderFormProps["errors"];
  disabled?: boolean;
}

function renderForm(options: RenderFormOptions = {}) {
  const onChange = vi.fn();
  const onCheck = vi.fn();

  function Harness() {
    const [value, setValue] = useState<OrderFormValue>({
      ...BASE_VALUE,
      ...options.value,
    });

    return (
      <OrderForm
        value={value}
        accounts={options.accounts ?? ACCOUNTS}
        errors={options.errors ?? {}}
        disabled={options.disabled}
        onChange={(patch) => {
          onChange(patch);
          setValue((current) => ({ ...current, ...patch }));
        }}
        onCheck={onCheck}
      />
    );
  }

  const view = render(<Harness />);
  return { ...view, onChange, onCheck };
}

afterEach(cleanup);

describe("OrderForm", () => {
  it("показывает значения по умолчанию, подписи и подсказки", () => {
    renderForm();

    expect(screen.getByRole("combobox", { name: "Тикер" })).toHaveValue("RNFT");
    expect(screen.getByRole("combobox", { name: "Счёт" })).toHaveValue("acc-1");
    expect(
      screen.getByRole("option", { name: "Брокерский счёт" }),
    ).toBeInTheDocument();

    expect(screen.getByRole("button", { name: "Купить" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Продать" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByRole("button", { name: "Лимитная" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Рыночная" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByRole("button", { name: "Лучшая цена" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );

    expect(screen.getByRole("group", { name: "Направление" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Тип заявки" })).toBeInTheDocument();

    const quantity = screen.getByRole("spinbutton", {
      name: "Количество лотов",
    });
    expect(quantity).toHaveValue(null);
    expect(quantity).toHaveAttribute("min", "1");
    expect(quantity).toHaveAttribute("step", "1");

    expect(screen.getByRole("textbox", { name: "Цена" })).toHaveValue("");
    expect(
      screen.getByText("Шаг цены и коридор подставит проверка"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Проверить" })).toBeDisabled();

    const ticker = screen.getByRole("combobox", { name: "Тикер" });
    const listId = ticker.getAttribute("list");
    expect(listId).toBeTruthy();
    const datalist = document.getElementById(listId!);
    expect(datalist).not.toBeNull();
    expect(
      Array.from(datalist!.querySelectorAll("option")).map(
        (option) => option.value,
      ),
    ).toEqual(["RNFT", "SBER", "GAZP"]);
    for (const option of Array.from(datalist!.querySelectorAll("option"))) {
      expect(option).toHaveAttribute("label", "TQBR");
    }
  });

  it("при смене направления сохраняет количество и очищает цену", async () => {
    const user = userEvent.setup();
    const { onChange } = renderForm({
      value: { quantity: 3, price: "125.4" },
    });

    await user.click(screen.getByRole("button", { name: "Продать" }));

    expect(onChange).toHaveBeenCalledWith({ direction: "sell", price: "" });
    expect(screen.getByRole("button", { name: "Продать" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(
      screen.getByRole("spinbutton", { name: "Количество лотов" }),
    ).toHaveValue(3);
    expect(screen.getByRole("textbox", { name: "Цена" })).toHaveValue("");
  });

  it("скрывает и очищает цену для рыночной заявки", async () => {
    const user = userEvent.setup();
    const { onChange } = renderForm({
      value: { quantity: 2, price: "100" },
    });

    await user.click(screen.getByRole("button", { name: "Рыночная" }));

    expect(onChange).toHaveBeenCalledWith({ orderType: "market", price: "" });
    expect(screen.getByRole("button", { name: "Рыночная" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(
      screen.queryByRole("textbox", { name: "Цена" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("Шаг цены и коридор подставит проверка"),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("оценка по цене заявки")).not.toBeInTheDocument();
  });

  it("скрывает и очищает цену для заявки по лучшей цене", async () => {
    const user = userEvent.setup();
    const { onChange } = renderForm({
      value: { quantity: 2, price: "100" },
    });

    await user.click(screen.getByRole("button", { name: "Лучшая цена" }));

    expect(onChange).toHaveBeenCalledWith({ orderType: "bestprice", price: "" });
    expect(screen.getByRole("button", { name: "Лучшая цена" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(
      screen.queryByRole("textbox", { name: "Цена" }),
    ).not.toBeInTheDocument();
  });

  it("показывает оценку в рублях и убирает её при очистке цены", async () => {
    const user = userEvent.setup();
    renderForm({ value: { quantity: 3, price: "125.4" } });

    expect(screen.getByText("≈ 376 ₽")).toBeInTheDocument();
    expect(screen.getByText("оценка по цене заявки")).toBeInTheDocument();

    await user.clear(screen.getByRole("textbox", { name: "Цена" }));

    expect(screen.queryByText("≈ 376 ₽")).not.toBeInTheDocument();
    expect(screen.queryByText("оценка по цене заявки")).not.toBeInTheDocument();
  });

  it("блокирует «Проверить» при пустом тикере", () => {
    renderForm({ value: { ticker: "", quantity: 2, price: "100" } });

    expect(screen.getByRole("combobox", { name: "Тикер" })).toHaveValue("");
    expect(screen.getByRole("button", { name: "Проверить" })).toBeDisabled();
  });

  it("блокирует «Проверить» при нулевом количестве", () => {
    renderForm({ value: { quantity: 0, price: "100" } });

    expect(
      screen.getByRole("spinbutton", { name: "Количество лотов" }),
    ).toHaveValue(0);
    expect(screen.getByRole("button", { name: "Проверить" })).toBeDisabled();
  });

  it("блокирует «Проверить» при нецелом количестве лотов", () => {
    renderForm({ value: { quantity: 1.5, price: "100" } });

    expect(screen.getByRole("button", { name: "Проверить" })).toBeDisabled();
  });

  it("блокирует «Проверить» при пустой цене лимитной заявки", () => {
    renderForm({ value: { quantity: 2, price: "" } });

    expect(screen.getByRole("textbox", { name: "Цена" })).toHaveValue("");
    expect(screen.getByRole("button", { name: "Проверить" })).toBeDisabled();
  });

  it("включает «Проверить» и вызывает onCheck при заполненной заявке", async () => {
    const user = userEvent.setup();
    const { onCheck } = renderForm({
      value: { quantity: 2, price: "100" },
    });

    const button = screen.getByRole("button", { name: "Проверить" });
    expect(button).toBeEnabled();

    await user.click(button);

    expect(onCheck).toHaveBeenCalledTimes(1);
  });

  it("блокирует кнопку и поля при disabled", () => {
    renderForm({
      value: { quantity: 2, price: "100" },
      disabled: true,
    });

    expect(screen.getByRole("button", { name: "Проверить" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Тикер" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Счёт" })).toBeDisabled();
  });

  it("показывает ошибку поля с role=alert и связывает её aria-describedby", () => {
    renderForm({
      value: { quantity: 2, price: "100" },
      errors: { ticker: "Укажите тикер" },
    });

    const ticker = screen.getByRole("combobox", { name: "Тикер" });
    const alert = screen.getByRole("alert");

    expect(alert).toHaveTextContent("Укажите тикер");
    expect(alert.id).not.toBe("");
    expect(ticker.getAttribute("aria-describedby")?.split(" ")).toContain(
      alert.id,
    );
    expect(ticker).toHaveAttribute("aria-invalid", "true");
  });

  it("связывает ошибку цены с полем и сохраняет подсказку", () => {
    renderForm({
      value: { quantity: 2, price: "" },
      errors: { price: "Укажите цену" },
    });

    const price = screen.getByRole("textbox", { name: "Цена" });
    const alert = screen.getByRole("alert");
    const hint = screen.getByText("Шаг цены и коридор подставит проверка");
    const describedBy = price.getAttribute("aria-describedby")?.split(" ") ?? [];

    expect(alert).toHaveTextContent("Укажите цену");
    expect(describedBy).toContain(alert.id);
    expect(describedBy).toContain(hint.id);
  });

  it("показывает disabled-опцию, когда счёт не загружен", () => {
    renderForm({ value: { accountId: "" }, accounts: [] });

    const select = screen.getByRole("combobox", { name: "Счёт" });
    const option = screen.getByRole("option", { name: "Счёт не загружен" });

    expect(select).toHaveValue("");
    expect(option).toBeDisabled();
    expect(screen.getByRole("button", { name: "Проверить" })).toBeDisabled();
  });

  it("подставляет класс TQBR при выборе бумаги из подсказок", async () => {
    const user = userEvent.setup();
    const { onChange } = renderForm();

    const ticker = screen.getByRole("combobox", { name: "Тикер" });
    await user.clear(ticker);
    await user.type(ticker, "SBER");

    expect(onChange).toHaveBeenCalledWith({ ticker: "SBER", classCode: "TQBR" });
  });

  it("переводит фокус по полям с клавиатуры", async () => {
    const user = userEvent.setup();
    renderForm();

    await user.tab();
    expect(screen.getByRole("combobox", { name: "Тикер" })).toHaveFocus();

    await user.tab();
    expect(screen.getByRole("combobox", { name: "Счёт" })).toHaveFocus();

    await user.tab();
    expect(screen.getByRole("button", { name: "Купить" })).toHaveFocus();
  });
});
