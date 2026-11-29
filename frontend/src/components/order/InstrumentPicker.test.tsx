import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { type InstrumentCard, type InstrumentSummary } from "@/api/types";
import { type InstrumentView } from "./instrument";

const listInstruments = vi.fn();
const fetchInstrument = vi.fn();

vi.mock("@/api/client", async () => {
  const actual = await vi.importActual<typeof import("@/api/client")>("@/api/client");
  return {
    ...actual,
    listInstruments: (...args: unknown[]) => listInstruments(...args),
    fetchInstrument: (...args: unknown[]) => fetchInstrument(...args),
  };
});

import { ApiError } from "@/api/client";
import InstrumentPicker from "./InstrumentPicker";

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

const QUIK: InstrumentSummary = {
  ticker: "QUIK",
  classCode: "TQTF",
  instrumentUid: "uid-quik",
  name: "Квалифицированный фонд",
  kind: "etf",
  lotSize: null,
  currency: "RUB",
  forQualInvestor: true,
  weekend: true,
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

const NO_INSTRUMENT: InstrumentView = {
  ticker: "",
  name: "",
  price: null,
  currency: "rub",
  lotSize: null,
};

const SBER_VIEW: InstrumentView = {
  ticker: "SBER",
  name: "Сбербанк",
  price: null,
  currency: "RUB",
  lotSize: 10,
};

function renderPicker(value: InstrumentView = NO_INSTRUMENT) {
  const onSelect = vi.fn();
  render(<InstrumentPicker value={value} onSelect={onSelect} />);
  return { onSelect };
}

async function openPicker() {
  await userEvent.click(screen.getByRole("button", { name: "Выбрать бумагу" }));
  return screen.findByRole("combobox", { name: "Поиск бумаги" });
}

beforeEach(() => {
  listInstruments.mockReset().mockResolvedValue({ contractVersion: 1, items: [SBER] });
  fetchInstrument.mockReset().mockResolvedValue({ contractVersion: 1, instrument: SBER_CARD });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("выбор бумаги: список", () => {
  it("на пустой строке показывает избранное клиента", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER, QUIK] });
    renderPicker();
    await openPicker();

    expect(listInstruments).toHaveBeenCalledWith({}, expect.objectContaining({ signal: expect.anything() }));
    expect(await screen.findByRole("option", { name: /Сбербанк/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Квалифицированный фонд/ })).toBeInTheDocument();
  });

  it("пустое избранное даёт подсказку, а не ошибку", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [] });
    renderPicker();
    await openPicker();

    expect(await screen.findByText("Начните вводить тикер или название")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("бумага «только для квала» не скрывается: метки и лотность", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER, QUIK] });
    renderPicker();
    await openPicker();

    const sber = await screen.findByRole("option", { name: /Сбербанк/ });
    expect(sber).toHaveTextContent("SBER");
    expect(sber).toHaveTextContent("акция");
    expect(sber).toHaveTextContent("лот 10");

    // Квалификационная бумага видна с метками, а не выброшена из списка.
    const quik = screen.getByRole("option", { name: /Квалифицированный фонд/ });
    expect(quik).toHaveTextContent("фонд");
    expect(quik).toHaveTextContent("только для квала");
    expect(quik).toHaveTextContent("выходные");
    // Лотность не пришла из поиска — строку она не выдумывает.
    expect(quik).not.toHaveTextContent(/лот /);
  });
});

describe("выбор бумаги: поиск", () => {
  it("не уходит раньше 350 мс и не уходит на один символ", async () => {
    vi.useFakeTimers();
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER] });
    renderPicker();
    fireEvent.click(screen.getByRole("button", { name: "Выбрать бумагу" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(listInstruments).toHaveBeenCalledTimes(1);
    listInstruments.mockClear();

    const input = screen.getByRole("combobox", { name: "Поиск бумаги" });

    fireEvent.change(input, { target: { value: "S" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(listInstruments).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: "SB" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(349);
    });
    expect(listInstruments).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(listInstruments).toHaveBeenCalledTimes(1);
    expect(listInstruments.mock.calls[0][0]).toEqual({ query: "SB" });
  });

  it("отменяет прошлый запрос, когда строка изменилась", async () => {
    vi.useFakeTimers();
    renderPicker();
    fireEvent.click(screen.getByRole("button", { name: "Выбрать бумагу" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    listInstruments.mockClear();
    // Первый поиск остаётся в воздухе: проверяем именно отмену по сигналу.
    listInstruments.mockImplementation(() => new Promise(() => undefined));

    const input = screen.getByRole("combobox", { name: "Поиск бумаги" });
    fireEvent.change(input, { target: { value: "SB" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(350);
    });
    expect(listInstruments).toHaveBeenCalledTimes(1);
    const firstSignal = (listInstruments.mock.calls[0][1] as { signal: AbortSignal }).signal;
    expect(firstSignal.aborted).toBe(false);

    fireEvent.change(input, { target: { value: "SBE" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(350);
    });

    expect(listInstruments).toHaveBeenCalledTimes(2);
    expect(firstSignal.aborted).toBe(true);
  });
});

describe("выбор бумаги: карточка", () => {
  it("применяет выбор только после ответа карточки", async () => {
    let resolveCard: ((value: unknown) => void) | undefined;
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER] });
    fetchInstrument.mockReturnValue(new Promise((resolve) => {
      resolveCard = resolve;
    }));
    const { onSelect } = renderPicker();
    await openPicker();

    await userEvent.click(await screen.findByRole("option", { name: /Сбербанк/ }));

    expect(fetchInstrument).toHaveBeenCalledWith("uid-sber", expect.objectContaining({ signal: expect.anything() }));
    // Карточка ещё не пришла: экран по-прежнему без бумаги.
    expect(onSelect).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Выбрать бумагу" })).toBeInTheDocument();

    await act(async () => {
      resolveCard?.({ contractVersion: 1, instrument: SBER_CARD });
    });
    expect(onSelect).toHaveBeenCalledWith(SBER_CARD);
  });

  it("сбой карточки показывает ошибку и оставляет прежнюю бумагу", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [QUIK] });
    fetchInstrument.mockRejectedValue(new ApiError("MCP_TIMEOUT", "Каталог не ответил.", 504));
    const { onSelect } = renderPicker(SBER_VIEW);
    await userEvent.click(screen.getByRole("button", { name: "Бумага: Сбербанк" }));

    await userEvent.click(await screen.findByRole("option", { name: /Квалифицированный фонд/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Каталог недоступен");
    expect(onSelect).not.toHaveBeenCalled();
    // Прежняя бумага на месте: экран не остаётся без бумаги из-за сбоя карточки.
    expect(screen.getByRole("button", { name: "Бумага: Сбербанк" })).toBeInTheDocument();
  });
});

describe("выбор бумаги: ошибки каталога", () => {
  it("429 с заголовком Retry-After объясняет секунды и даёт повтор", async () => {
    listInstruments.mockRejectedValueOnce(
      new ApiError("INSTRUMENTS_BUDGET_EXHAUSTED", "Бюджет запросов исчерпан.", 429, null, 12),
    );
    renderPicker();
    await openPicker();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Слишком часто: подождите 12 с");

    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER] });
    await userEvent.click(screen.getByRole("button", { name: "Повторить" }));

    expect(await screen.findByRole("option", { name: /Сбербанк/ })).toBeInTheDocument();
  });

  it("429 без заголовка не выдумывает секунды из текста ошибки", async () => {
    // В сообщении есть «через 12 с», но числа в свободном тексте — не данные: секунд нет.
    listInstruments.mockRejectedValueOnce(
      new ApiError("INSTRUMENTS_BUDGET_EXHAUSTED", "Бюджет исчерпан: повторите через 12 с.", 429),
    );
    renderPicker();
    await openPicker();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Слишком часто: повторите позже");
    expect(alert).not.toHaveTextContent("12");
  });

  it("секунды берутся из details тела ошибки", async () => {
    listInstruments.mockRejectedValueOnce(
      new ApiError("INSTRUMENTS_BUDGET_EXHAUSTED", "Бюджет исчерпан.", 429, { retry_after: 30 }),
    );
    renderPicker();
    await openPicker();

    expect(await screen.findByRole("alert")).toHaveTextContent("Слишком часто: подождите 30 с");
  });

  it("таймаут поиска 504 показывает «Каталог недоступен» и повтор, а не отказ проверки", async () => {
    listInstruments.mockReset();
    listInstruments.mockResolvedValueOnce({ contractVersion: 1, items: [SBER] });
    listInstruments.mockRejectedValueOnce(new ApiError("MCP_TIMEOUT", "Каталог не ответил.", 504));
    renderPicker();
    const input = await openPicker();

    await userEvent.type(input, "SB");

    const alert = await screen.findByRole("alert", {}, { timeout: 3000 });
    expect(alert).toHaveTextContent("Каталог недоступен");
    expect(within(alert).getByRole("button", { name: "Повторить" })).toBeInTheDocument();
    expect(screen.queryByText(/Проверка не удалась/)).toBeNull();
    // Списка нет — ссылке на него в разметке тоже не место.
    expect(input).not.toHaveAttribute("aria-controls");
  });

  it("сетевой сбой говорит «каталог недоступен» и даёт повтор", async () => {
    listInstruments.mockRejectedValueOnce(new ApiError("NETWORK", "Сервер недоступен.", 0));
    renderPicker();
    await openPicker();

    expect(await screen.findByRole("alert")).toHaveTextContent("Каталог недоступен");
    expect(screen.queryByText(/Проверка не удалась/)).toBeNull();

    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER] });
    await userEvent.click(screen.getByRole("button", { name: "Повторить" }));

    expect(await screen.findByRole("option", { name: /Сбербанк/ })).toBeInTheDocument();
  });

  it("сбой поиска не отменяет прежнюю бумагу и не выглядит отказом проверки", async () => {
    listInstruments.mockRejectedValueOnce(new ApiError("MCP_UNAVAILABLE", "MCP недоступен.", 503));
    renderPicker(SBER_VIEW);
    await userEvent.click(screen.getByRole("button", { name: "Бумага: Сбербанк" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Каталог недоступен");
    expect(screen.getByRole("button", { name: "Бумага: Сбербанк" })).toBeInTheDocument();
  });
});

describe("выбор бумаги: доступность списка", () => {
  it("Escape закрывает список и возвращает фокус на триггер", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER] });
    renderPicker();
    const trigger = screen.getByRole("button", { name: "Выбрать бумагу" });
    await userEvent.click(trigger);
    await screen.findByRole("combobox", { name: "Поиск бумаги" });

    await userEvent.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Поиск бумаги" })).toBeNull());
    expect(listInstruments).toHaveBeenCalledTimes(1);
    expect(trigger).toHaveFocus();
  });

  it("клик вне списка закрывает его", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER] });
    renderPicker();
    const trigger = screen.getByRole("button", { name: "Выбрать бумагу" });
    await userEvent.click(trigger);
    await screen.findByRole("option", { name: /Сбербанк/ });

    // Клик по телу документа — вне корня пикера: список закрывается.
    // Фокус здесь остаётся там, куда его увёл клик; возврат фокуса на триггер
    // проверяется клавиатурными путями (Escape и выбор строки), как у листа.
    await userEvent.click(document.body);

    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Поиск бумаги" })).toBeNull());
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("выбор строки закрывает список и возвращает фокус на триггер", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER] });
    const { onSelect } = renderPicker();
    const trigger = screen.getByRole("button", { name: "Выбрать бумагу" });
    await userEvent.click(trigger);

    await userEvent.click(await screen.findByRole("option", { name: /Сбербанк/ }));

    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Поиск бумаги" })).toBeNull());
    expect(onSelect).toHaveBeenCalledWith(SBER_CARD);
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
  });

  it("стрелки двигают подсветку, Enter выбирает подсвеченную строку", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER, QUIK] });
    const { onSelect } = renderPicker();
    const input = await openPicker();

    const [first, second] = await screen.findAllByRole("option");
    expect(first).toHaveAttribute("aria-selected", "true");
    expect(input).toHaveAttribute("aria-activedescendant", first.id);

    await userEvent.type(input, "{ArrowDown}");
    expect(second).toHaveAttribute("aria-selected", "true");
    expect(first).toHaveAttribute("aria-selected", "false");
    expect(input).toHaveAttribute("aria-activedescendant", second.id);

    await userEvent.type(input, "{ArrowUp}");
    expect(first).toHaveAttribute("aria-selected", "true");

    // Enter выбирает именно подсвеченную строку — SBER, а не вторую.
    await userEvent.type(input, "{Enter}");

    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(SBER_CARD));
    expect(fetchInstrument).toHaveBeenCalledWith(
      "uid-sber",
      expect.objectContaining({ signal: expect.anything() }),
    );
  });

  it("раскрытие, ссылка на список и живой регион отражают состояние", async () => {
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER] });
    renderPicker();
    const trigger = screen.getByRole("button", { name: "Выбрать бумагу" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    const input = screen.getByRole("combobox", { name: "Поиск бумаги" });
    expect(input).toHaveAttribute("aria-expanded", "true");

    const listbox = await screen.findByRole("listbox", { name: "Бумаги" });
    expect(input).toHaveAttribute("aria-controls", listbox.id);
    // Приход результатов диктор слышит через живой регион.
    expect(within(screen.getByRole("status")).getByText("Найдено: 1 бумага")).toBeInTheDocument();
  });

  it("во время поиска живой регион говорит «Ищем бумагу...»", async () => {
    // Запрос не отвечает: состояние загрузки держится.
    listInstruments.mockReturnValue(new Promise(() => undefined));
    renderPicker();
    await userEvent.click(screen.getByRole("button", { name: "Выбрать бумагу" }));

    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("aria-live", "polite");
    expect(within(status).getByText("Ищем бумагу...")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Поиск бумаги" })).not.toHaveAttribute("aria-controls");
  });
});
