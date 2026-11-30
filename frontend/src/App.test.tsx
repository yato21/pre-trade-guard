import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { checkFor, ACCOUNT, SBER, SBER_CARD } from "@/test/fixtures/instruments";

const postCheck = vi.fn();
const postOrder = vi.fn();
const listAccounts = vi.fn();
const listInstruments = vi.fn();
const fetchInstrument = vi.fn();

vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return {
    ...actual,
    listAccounts: (...args: unknown[]) => listAccounts(...args),
    postCheck: (...args: unknown[]) => postCheck(...args),
    postOrder: (...args: unknown[]) => postOrder(...args),
    listInstruments: (...args: unknown[]) => listInstruments(...args),
    fetchInstrument: (...args: unknown[]) => fetchInstrument(...args),
  };
});

import App from "./App";

/** Ответ проверки — про выбранную бумагу: сервер отвечает о той, которую проверил. */
const SBER_CHECK = checkFor(SBER_CARD);

/** Бумага выбирается клиентом: экран больше не подставляет её сам. */
async function chooseSber() {
  await userEvent.click(screen.getByRole("button", { name: "Выбрать бумагу" }));
  await userEvent.click(await screen.findByRole("option", { name: /Сбербанк/ }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Бумага: Сбербанк" })).toBeInTheDocument(),
  );
}

// Пустая форма, расчёт по вводу и лист деталей проверяются в OrderScreen.test.tsx
// (V-M-ORDER-SCREEN): здесь остаётся только то, что даёт сборка App с настоящим
// клиентом из модуля, — отправка заявки и степпер.
describe("App: сквозной путь через клиент из модуля", () => {
  beforeEach(() => {
    postCheck.mockReset().mockResolvedValue(SBER_CHECK);
    postOrder.mockReset().mockResolvedValue({
      contractVersion: 1,
      orderId: "ord-1",
      status: "EXECUTION_REPORT_STATUS_NEW",
      instrument: { ticker: "SBER", classCode: "TQBR" },
      direction: "buy",
      quantity: 10,
      orderType: "market",
      createdAt: "2026-11-17T13:00:00Z",
      warnings: [],
    });
    listAccounts.mockReset().mockResolvedValue([ACCOUNT]);
    listInstruments.mockReset().mockResolvedValue({ contractVersion: 1, items: [SBER] });
    fetchInstrument.mockReset().mockResolvedValue({ contractVersion: 1, instrument: SBER_CARD });
  });

  it("отправляет заявку и показывает номер", async () => {
    render(<App />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());
    await chooseSber();
    await userEvent.type(screen.getByLabelText("Количество"), "3");

    const cta = screen.getByTestId("order-cta");
    await waitFor(() => expect(cta).toBeEnabled(), { timeout: 3000 });
    await userEvent.click(cta);

    await waitFor(() => expect(postOrder).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/ord-1/)).toBeInTheDocument();
  });

  it("степпер меняет количество и пересчитывает заявку", async () => {
    render(<App />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());
    await chooseSber();
    await userEvent.type(screen.getByLabelText("Количество"), "10");

    await userEvent.click(screen.getByRole("button", { name: "Больше" }));

    expect(screen.getByLabelText("Количество")).toHaveValue("11");
  });
});
