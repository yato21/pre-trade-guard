import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { checkFixture } from "./test/fixtures/check";

const postCheck = vi.fn();
const postOrder = vi.fn();
const listAccounts = vi.fn();

vi.mock("./api/client", async () => {
  const actual = await vi.importActual<typeof import("./api/client")>("./api/client");
  return {
    ...actual,
    listAccounts: (...args: unknown[]) => listAccounts(...args),
    postCheck: (...args: unknown[]) => postCheck(...args),
    postOrder: (...args: unknown[]) => postOrder(...args),
  };
});

import App from "./App";

describe("App", () => {
  beforeEach(() => {
    postCheck.mockReset().mockResolvedValue(checkFixture);
    postOrder.mockReset().mockResolvedValue({
      contractVersion: 1,
      orderId: "ord-1",
      status: "EXECUTION_REPORT_STATUS_NEW",
      instrument: { ticker: "RNFT", classCode: "TQBR" },
      direction: "buy",
      quantity: 10,
      orderType: "market",
      createdAt: "2026-11-17T13:00:00Z",
      warnings: [],
    });
    listAccounts.mockReset().mockResolvedValue([{ id: "acc-1", name: "Брокерский", type: "BROKER", status: "OPEN" }]);
  });

  it("renders the form and waits for a check", async () => {
    render(<App />);

    expect(screen.getByRole("heading", { name: "Проверка заявки" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Счёт")).toHaveValue("Брокерский"));
    expect(screen.getByText("Карточка появится после проверки заявки.")).toBeInTheDocument();
  });

  it("runs the check and renders the card", async () => {
    render(<App />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());

    await userEvent.click(screen.getByRole("button", { name: "Проверить" }));

    await waitFor(() => expect(postCheck).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("RNFT")).toBeInTheDocument();
    expect(postCheck.mock.calls[0][0]).toMatchObject({ accountId: "acc-1", orderType: "market", quantity: 10 });
  });

  it("sends only after the check and shows the order id", async () => {
    render(<App />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());

    const send = screen.getByRole("button", { name: /Отправить в песочницу/ });
    expect(send).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "Проверить" }));
    await waitFor(() => expect(send).toBeEnabled());

    await userEvent.click(send);

    await waitFor(() => expect(postOrder).toHaveBeenCalledTimes(1));
    expect(postOrder.mock.calls[0][0].idempotencyKey).toMatch(/[0-9a-z-]{8,}/i);
    expect(await screen.findByText(/ord-1/)).toBeInTheDocument();
    expect(screen.getByText("принята")).toBeInTheDocument();
    expect(screen.queryByText("EXECUTION_REPORT_STATUS_NEW")).not.toBeInTheDocument();
  });

  it("marks the card stale when the form changes", async () => {
    render(<App />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());
    await userEvent.click(screen.getByRole("button", { name: "Проверить" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /Отправить в песочницу/ })).toBeEnabled());

    await userEvent.clear(screen.getByLabelText("Количество лотов"));
    await userEvent.type(screen.getByLabelText("Количество лотов"), "20");

    expect(await screen.findByRole("status")).toHaveTextContent("Заявка изменилась после проверки");
    expect(screen.getByRole("button", { name: /Отправить в песочницу/ })).toBeDisabled();
  });
});


  it("блокирует «Применить», пока идёт пересчёт", async () => {
    let resolveCheck: ((value: typeof checkFixture) => void) | undefined;
    postCheck
      .mockReset()
      .mockResolvedValueOnce(checkFixture)
      .mockReturnValueOnce(new Promise((resolve) => {
        resolveCheck = resolve;
      }));
    render(<App />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());

    await userEvent.click(screen.getByRole("button", { name: "Проверить" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Применить" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Проверить" }));

    expect(screen.getByRole("button", { name: "Применить" })).toBeDisabled();
    resolveCheck?.(checkFixture);
    await waitFor(() => expect(screen.getByRole("button", { name: "Применить" })).toBeEnabled());
  });
