import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import Badge from "./Badge";
import Button from "./Button";
import Combobox from "./Combobox";
import SegmentedControl from "./SegmentedControl";
import Select from "./Select";

function TickerHarness() {
  const [value, setValue] = useState("RNFT");
  return (
    <Combobox
      id="ticker"
      value={value}
      options={[
        { value: "RNFT", hint: "TQBR" },
        { value: "SBER", hint: "TQBR" },
        { value: "GAZP", hint: "TQBR" },
      ]}
      onChange={setValue}
    />
  );
}

describe("ui primitives", () => {
  it("combobox показывает все подсказки на фокусе и фильтрует по вводу", async () => {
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

  it("combobox выбирает подсказку стрелками и Enter", async () => {
    const user = userEvent.setup();
    render(<TickerHarness />);
    const input = screen.getByRole("combobox");

    await user.click(input);
    await user.keyboard("{ArrowDown}{ArrowDown}{Enter}");

    expect(input).toHaveValue("SBER");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("select рисует собственный шеврон и варианты", () => {
    render(
      <Select aria-label="Счёт" defaultValue="acc-1">
        <option value="acc-1">Брокерский счёт</option>
        <option value="acc-2">ИИС</option>
      </Select>,
    );

    const select = screen.getByRole("combobox", { name: "Счёт" });
    expect(select).toHaveClass("ui-control");
    expect(select.parentElement?.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByRole("option", { name: "ИИС" })).toBeInTheDocument();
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
