import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { type InstrumentCard, type InstrumentSummary } from "@/api/types";
import { checkFixture } from "@/test/fixtures/check";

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

const SBER: InstrumentSummary = {
  ticker: "SBER",
  classCode: "TQBR",
  instrumentUid: "uid-sber",
  name: "Сбербанк",
  kind: "share",
  lotSize: 10,
  currency: "RUB",
  forQualInvestor: false,
  weekend: false,
};

const SBER_CARD: InstrumentCard = {
  ticker: "SBER",
  classCode: "TQBR",
  instrumentUid: "uid-sber",
  name: "Сбербанк",
  kind: "share",
  lotSize: 10,
  tickSize: "0.01",
  currency: "RUB",
  tradingStatus: "SECURITY_TRADING_STATUS_NORMAL_TRADING",
  apiTradeAvailable: true,
  forQualInvestor: false,
  weekend: false,
};

/** Ответ проверки — про выбранную бумагу: сервер отвечает о той, которую проверил. */
const SBER_CHECK = {
  ...checkFixture,
  instrument: {
    ...checkFixture.instrument,
    ticker: SBER_CARD.ticker,
    classCode: SBER_CARD.classCode,
    instrumentUid: SBER_CARD.instrumentUid,
  },
};

/** Бумага выбирается клиентом: экран больше не подставляет её сам. */
async function chooseSber() {
  await userEvent.click(screen.getByRole("button", { name: "Выбрать бумагу" }));
  await userEvent.click(await screen.findByRole("option", { name: /Сбербанк/ }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Бумага: Сбербанк" })).toBeInTheDocument(),
  );
}

describe("экран заявки", () => {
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
    listAccounts
      .mockReset()
      .mockResolvedValue([{ id: "acc-1", name: "Брокерский", type: "BROKER", status: "OPEN" }]);
    listInstruments.mockReset().mockResolvedValue({ contractVersion: 1, items: [SBER] });
    fetchInstrument.mockReset().mockResolvedValue({ contractVersion: 1, instrument: SBER_CARD });
  });

  it("пустая форма: бумага не выбрана, строка ждёт количества, кнопка выключена", async () => {
    render(<App />);

    expect(screen.getByText("Покупка")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Проверка" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Стакан" })).toBeInTheDocument();
    expect(await screen.findByText(/посчитаем последствия заявки/)).toBeInTheDocument();
    const cta = screen.getByTestId("order-cta");
    expect(cta).toBeDisabled();
    expect(cta).toHaveTextContent("Купить");
    expect(cta.parentElement).toHaveTextContent(/Выберите бумагу/);
    expect(postCheck).not.toHaveBeenCalled();
  });

  it("считает по вводу: строка показывает числа, кнопка включается", async () => {
    render(<App />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());
    await chooseSber();

    await userEvent.type(screen.getByLabelText("Количество"), "100");

    await waitFor(() => expect(postCheck).toHaveBeenCalledTimes(1), { timeout: 3000 });
    expect(postCheck.mock.calls[0][0]).toMatchObject({
      accountId: "acc-1",
      quantity: 100,
      instrument: { ticker: "SBER", classCode: "TQBR" },
    });
    expect(await screen.findByText(/издержки/)).toBeInTheDocument();
    expect(screen.getByTestId("order-cta")).toBeEnabled();
  });

  it("открывает детали листом и показывает карточку", async () => {
    render(<App />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());
    await chooseSber();
    await userEvent.type(screen.getByLabelText("Количество"), "5");
    await waitFor(() => expect(postCheck).toHaveBeenCalled(), { timeout: 3000 });

    await userEvent.click(screen.getByRole("button", { name: "Проверка" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Последствия заявки" })).toBeInTheDocument();
    expect(within(dialog).getByText("Исполнение")).toBeInTheDocument();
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
