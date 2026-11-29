import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import Badge from "./Badge";
import Button from "./Button";
import Dropdown from "./Dropdown";

const ACCOUNTS = [
  { value: "acc-1", label: "Брокерский счёт" },
  { value: "acc-2", label: "ИИС" },
];

function AccountHarness({ onChange }: { onChange?: (value: string) => void } = {}) {
  const [value, setValue] = useState("acc-1");
  return (
    <Dropdown
      value={value}
      options={ACCOUNTS}
      onChange={(next) => {
        setValue(next);
        onChange?.(next);
      }}
      label="Счёт"
      triggerClassName="chip"
    />
  );
}

describe("ui primitives", () => {
  it("dropdown показывает выбранное и открывает список нажатием", async () => {
    const user = userEvent.setup();
    render(<AccountHarness />);
    const trigger = screen.getByRole("combobox", { name: "Счёт" });

    expect(trigger).toHaveTextContent("Брокерский счёт");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    await user.click(trigger);

    expect(trigger).toHaveAttribute("aria-expanded", "true");
    const options = within(screen.getByRole("listbox")).getAllByRole("option");
    expect(options).toHaveLength(2);
    expect(options[0]).toHaveAttribute("aria-selected", "true");
  });

  it("dropdown выбирает стрелками и Enter, выбранный пункт помечен", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<AccountHarness onChange={onChange} />);

    await user.click(screen.getByRole("combobox", { name: "Счёт" }));
    await user.keyboard("{ArrowDown}{Enter}");

    expect(onChange).toHaveBeenCalledWith("acc-2");
    expect(screen.getByRole("combobox", { name: "Счёт" })).toHaveTextContent("ИИС");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("dropdown закрывается по Escape и по клику вне", async () => {
    const user = userEvent.setup();
    render(
      <div>
        <AccountHarness />
        <button type="button">Снаружи</button>
      </div>,
    );
    const trigger = screen.getByRole("combobox", { name: "Счёт" });

    await user.click(trigger);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    await user.click(trigger);
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Снаружи" }));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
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

describe("dropdown: клавиатура и состояния", () => {
  it("активный пункт объявляется с кнопки, выбранный помечен", async () => {
    const user = userEvent.setup();
    render(<AccountHarness />);
    const trigger = screen.getByRole("combobox", { name: "Счёт" });

    await user.click(trigger);
    const active = screen.getByRole("option", { name: /Брокерский/ });
    expect(trigger).toHaveAttribute("aria-activedescendant", active.id);

    await user.keyboard("{ArrowDown}");
    const next = screen.getByRole("option", { name: /ИИС/ });
    expect(trigger).toHaveAttribute("aria-activedescendant", next.id);
    expect(next).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("option", { name: /Брокерский/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("Tab закрывает список, выключенный список не открывается", async () => {
    const user = userEvent.setup();
    const { unmount } = render(
      <div>
        <AccountHarness />
        <button type="button">Снаружи</button>
      </div>,
    );
    const trigger = screen.getByRole("combobox", { name: "Счёт" });

    await user.click(trigger);
    await user.tab();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();

    unmount();
    render(
      <Dropdown
        value="acc-1"
        options={ACCOUNTS}
        onChange={() => undefined}
        label="Счёт"
        disabled
      />,
    );
    await user.click(screen.getByRole("combobox", { name: "Счёт" }));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });
});
