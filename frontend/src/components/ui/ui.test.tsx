import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import Badge from "./Badge";
import Button from "./Button";
import Dropdown from "./Dropdown";
import SegmentedControl from "./SegmentedControl";

const TICKERS = [
  { value: "RNFT", label: "RNFT", hint: "TQBR" },
  { value: "SBER", label: "SBER", hint: "TQBR" },
  { value: "GAZP", label: "GAZP", hint: "TQBR" },
];

function TickerHarness() {
  const [value, setValue] = useState("RNFT");
  return <Dropdown id="ticker" value={value} options={TICKERS} onChange={setValue} searchable />;
}

function AccountHarness() {
  const [value, setValue] = useState("acc-1");
  return (
    <Dropdown
      id="account"
      value={value}
      options={[
        { value: "acc-1", label: "Брокерский счёт" },
        { value: "acc-2", label: "ИИС" },
      ]}
      onChange={setValue}
    />
  );
}

describe("ui primitives", () => {
  it("searchable dropdown показывает все подсказки на фокусе и фильтрует по вводу", async () => {
    const user = userEvent.setup();
    render(<TickerHarness />);
    const input = screen.getByRole("combobox");

    await user.click(input);
    expect(within(screen.getByRole("listbox")).getAllByRole("option")).toHaveLength(3);

    await user.clear(input);
    await user.type(input, "sb");
    const filtered = within(screen.getByRole("listbox")).getAllByRole("option");
    expect(filtered).toHaveLength(1);
    expect(filtered[0]).toHaveTextContent("SBER");
  });

  it("searchable dropdown выбирает подсказку стрелками и Enter", async () => {
    const user = userEvent.setup();
    render(<TickerHarness />);
    const input = screen.getByRole("combobox");

    await user.click(input);
    await user.keyboard("{ArrowDown}{ArrowDown}{Enter}");

    expect(input).toHaveValue("SBER");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("обычный dropdown показывает подпись, открывается и выбирает значение", async () => {
    const user = userEvent.setup();
    render(<AccountHarness />);
    const input = screen.getByRole("combobox");

    expect(input).toHaveValue("Брокерский счёт");
    expect(input).toHaveAttribute("readonly");

    await user.click(input);
    await user.click(screen.getByRole("option", { name: "ИИС" }));

    expect(input).toHaveValue("ИИС");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("segmented control сообщает выбранное значение", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <SegmentedControl
        label="Направление"
        value="buy"
        options={[
          { value: "buy", label: "Купить" },
          { value: "sell", label: "Продать" },
        ]}
        onChange={onChange}
      />,
    );

    expect(screen.getByRole("button", { name: "Купить" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Продать" }));
    expect(onChange).toHaveBeenCalledWith("sell");
  });

  it("button и badge используют общие классы", () => {
    render(
      <>
        <Button block variant="secondary" disabled>
          Отправить
        </Button>
        <Badge>оценка</Badge>
      </>,
    );

    const button = screen.getByRole("button", { name: "Отправить" });
    expect(button).toHaveClass("ui-button", "ui-button--secondary", "ui-button--block");
    expect(button).toBeDisabled();
    expect(screen.getByText("оценка")).toHaveClass("ui-badge");
  });
});
