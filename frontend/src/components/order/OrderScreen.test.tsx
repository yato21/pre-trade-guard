import { checkFixture } from "@/test/fixtures/check";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { type InstrumentCard, type InstrumentSummary } from "@/api/types";
import { type LiveHintApi } from "@/hooks/useLiveHint";

// Каталог — часть контура C-024: экран выбирает бумагу сам, поэтому клиент
// каталога мокается на уровне модуля, а не подставляется пропом.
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
import OrderScreen from "./OrderScreen";

const ACCOUNT = { id: "acc-1", name: "Брокерский", type: "BROKER", status: "OPEN" };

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

/**
 * Ответ проверки по выбранной бумаге: сервер отвечает про ту бумагу, которую проверил.
 * В тестах выбрана SBER, поэтому и проверка про SBER — иначе экран (правильно) не
 * показывает цену чужой бумаги, и сумма заявки не считается.
 */
const checkForSber = (
  instrument: Partial<typeof checkFixture.instrument> = {},
): typeof checkFixture => ({
  ...checkFixture,
  instrument: {
    ...checkFixture.instrument,
    // Переопределить можно лот и прочее, но бумагу — нет: проверка идёт про выбранную.
    ...instrument,
    ticker: SBER_CARD.ticker,
    classCode: SBER_CARD.classCode,
    instrumentUid: SBER_CARD.instrumentUid,
  },
});

beforeEach(() => {
  listInstruments.mockReset().mockResolvedValue({ contractVersion: 1, items: [SBER] });
  fetchInstrument.mockReset().mockResolvedValue({ contractVersion: 1, instrument: SBER_CARD });
});

function setup(postCheck: LiveHintApi["postCheck"]) {
  const api = {
    listAccounts: vi.fn().mockResolvedValue([ACCOUNT]),
    postOrder: vi.fn(),
    fetchNarrative: vi.fn(),
    fetchInvestigation: vi.fn(),
  };
  render(<OrderScreen api={api} liveApi={{ postCheck }} />);
  return api;
}

/** Выбор бумаги в шапке: открыть список и взять строку каталога. */
async function chooseSber() {
  await userEvent.click(screen.getByRole("button", { name: "Выбрать бумагу" }));
  await userEvent.click(await screen.findByRole("option", { name: /Сбербанк/ }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Бумага: Сбербанк" })).toBeInTheDocument(),
  );
}

async function typeQuantity(value: string) {
  await userEvent.type(screen.getByLabelText("Количество"), value);
}

/** Тип заявки выбирается списком: открыть пилюлю и нажать пункт. */
async function chooseOrderType(label: string) {
  await userEvent.click(screen.getByRole("combobox", { name: "Тип заявки" }));
  await userEvent.click(screen.getByRole("option", { name: label }));
}

describe("экран заявки: выбор бумаги", () => {
  it("старт без бумаги: кнопка выключена и объясняет, что бумагу нужно выбрать", async () => {
    const api = setup(vi.fn());
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    const cta = screen.getByTestId("order-cta");
    expect(cta).toBeDisabled();
    expect(cta).toHaveTextContent("Купить");
    expect(cta.parentElement).toHaveTextContent("Выберите бумагу — без неё заявку не проверить");
    expect(screen.getByRole("button", { name: "Выбрать бумагу" })).toBeInTheDocument();
    expect(screen.queryByTestId("notional-pill")).toBeNull();
  });

  it("шапка показывает имя бумаги из карточки, а тикер остаётся подписью", async () => {
    setup(vi.fn());
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Счёт" })).toBeInTheDocument());

    await chooseSber();

    expect(screen.getByText("Сбербанк")).toBeInTheDocument();
    expect(screen.getByText("SBER")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Бумага: Сбербанк" })).toBeInTheDocument();
  });

  it("сумма заявки считается сразу после выбора бумаги: лот из карточки, до проверки", async () => {
    // Проверка не отвечает: сумма не должна её ждать.
    const api = setup(vi.fn().mockImplementation(() => new Promise<never>(() => undefined)));
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    await chooseSber();
    await chooseOrderType("Лимитная заявка");
    await userEvent.type(screen.getByLabelText("Купить не дороже"), "100");
    await typeQuantity("2");

    // 100 ₽ × 2 лота × 10 бумаг в лоте = 2 000 ₽ — без ответа /check.
    const pill = await screen.findByTestId("notional-pill");
    expect(pill).toHaveTextContent(/2 000 ₽/);
    expect(pill).toHaveTextContent(/за 2 лота/);
    expect(screen.getByText(/Считаем по свежему стакану/)).toBeInTheDocument();
  });

  it("Enter при открытом списке выбирает бумагу, а не отправляет заявку", async () => {
    const postCheck = vi.fn();
    const api = setup(postCheck);
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    await userEvent.click(screen.getByRole("button", { name: "Выбрать бумагу" }));
    const input = await screen.findByRole("combobox", { name: "Поиск бумаги" });
    await userEvent.type(input, "{Enter}");

    expect(api.postOrder).not.toHaveBeenCalled();
    expect(postCheck).not.toHaveBeenCalled();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Бумага: Сбербанк" })).toBeInTheDocument(),
    );
  });
});

describe("экран заявки: состояния подсказки", () => {
  it("отказ квалификации: строка объясняет причину, кнопка открывает разбор", async () => {
    const api = setup(
      vi.fn().mockRejectedValue(new ApiError("QUALIFICATION_RESTRICTED", "Нужна квалификация.", 403)),
    );
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    await typeQuantity("10");

    expect(
      await screen.findByText("Проверка не выполнена", {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Бумага недоступна: нужна квалификация инвестора/)).toBeInTheDocument();

    // Отказ не оставляет клиента без действия: кнопка живая и открывает лист.
    const cta = screen.getByTestId("order-cta");
    expect(cta).toBeEnabled();
    expect(cta).toHaveTextContent("Проверить не удалось");
    expect(screen.getByText(/Нужна квалификация инвестора — заявка не пройдёт/)).toBeInTheDocument();

    await userEvent.click(cta);
    const sheet = await screen.findByRole("dialog", { name: "Последствия заявки" });
    expect(within(sheet).getByRole("button", { name: "Повторить проверку" })).toBeInTheDocument();
  });

  it("непроверенный профиль объясняется отдельно", async () => {
    const api = setup(
      vi.fn().mockRejectedValue(new ApiError("MCP_TIMEOUT", "Профиль не ответил.", 504)),
    );
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    await typeQuantity("10");

    // Живая строка объясняет коротко, подпись кнопки — что делать.
    expect(
      await screen.findByText(/Расчёт не показываем/, {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("order-cta").parentElement).toHaveTextContent(
      "Профиль счёта не получен: квалификация не проверена",
    );
    expect(screen.queryByText(/Бумага недоступна/)).toBeNull();
  });

  it("количество считается в лотах: сумма заявки включает размер лота", async () => {
    const api = setup(vi.fn().mockResolvedValue(checkForSber({ lotSize: 10 })));
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    await typeQuantity("100");

    // Цена середины 87,625 ₽ × 100 лотов × 10 бумаг в лоте = 87 625 ₽,
    // а не 8 763 ₽, которые получались, когда лот не учитывался.
    expect(await screen.findByText(/за 100 лотов/, {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText(/87 625 ₽/)).toBeInTheDocument();
    expect(screen.queryByText(/8 763 ₽/)).toBeNull();
    expect(screen.queryByText(/шт/)).toBeNull();
  });

  it("сетевой сбой даёт повтор, а не отказ", async () => {
    const api = setup(vi.fn().mockRejectedValue(new ApiError("NETWORK", "Сервер недоступен.", 0)));
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    await typeQuantity("10");

    expect(await screen.findByText("Проверка не удалась", {}, { timeout: 3000 })).toBeInTheDocument();
    const cta = screen.getByTestId("order-cta");
    expect(cta).toBeEnabled();
    expect(cta).toHaveTextContent("Проверить ещё раз");
  });

  it("лимитная заявка показывает поле цены", async () => {
    const api = setup(vi.fn().mockResolvedValue(checkFixture));
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    await chooseOrderType("Лимитная заявка");

    expect(screen.getByLabelText("Купить не дороже")).toBeInTheDocument();
  });

  it("рыночная и лучшая цена блок цены не показывают — как в оригинале", async () => {
    const api = setup(vi.fn().mockResolvedValue(checkFixture));
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    expect(screen.queryByLabelText("Купить не дороже")).toBeNull();
    expect(screen.queryByText("По рынку")).toBeNull();

    await chooseOrderType("Лучшая цена");
    expect(screen.queryByLabelText("Купить не дороже")).toBeNull();
    expect(screen.queryByText("По рынку")).toBeNull();
  });
});

describe("экран заявки: детали листа по требованию", () => {
  function setupDetails() {
    const narrative = { contractVersion: 1, requestId: "n-1", text: "Текст модели про заявку.", degraded: false, sources: [] };
    const api = {
      listAccounts: vi.fn().mockResolvedValue([ACCOUNT]),
      postOrder: vi.fn(),
      fetchNarrative: vi.fn().mockResolvedValue(narrative),
      fetchInvestigation: vi.fn().mockResolvedValue({ contractVersion: 1, requestId: "i-1", anomalies: [], facts: [], text: "", degraded: false, sources: [] }),
    };
    const liveApi = { postCheck: vi.fn().mockResolvedValue(checkFixture) };
    render(<OrderScreen api={api} liveApi={liveApi} />);
    return api;
  }

  it("лист, открытый до первого ответа, наполняется, когда ответ пришёл", async () => {
    const api = setupDetails();
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    // Открываем лист заранее: проверки ещё нет, значит и чисел, и текста тоже.
    await userEvent.click(screen.getByRole("button", { name: /Проверка/ }));
    expect(await screen.findByRole("dialog", { name: "Последствия заявки" })).toBeInTheDocument();
    expect(api.fetchNarrative).not.toHaveBeenCalled();

    await typeQuantity("100");

    expect(await screen.findByText("Текст модели про заявку.", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(api.fetchNarrative).toHaveBeenCalledTimes(1);
  });

  it("повторное открытие не запрашивает текст заново", async () => {
    const api = setupDetails();
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();
    await typeQuantity("100");
    await screen.findByText(/издержки/, {}, { timeout: 3000 });

    await userEvent.click(screen.getByRole("button", { name: /Проверка/ }));
    await screen.findByText("Текст модели про заявку.");
    expect(api.fetchNarrative).toHaveBeenCalledTimes(1);

    // В jsdom лист нижний: закрываем затемнением, как это делает клиент.
    await userEvent.click(screen.getByTestId("sheet-scrim"));
    await userEvent.click(screen.getByRole("button", { name: /Проверка/ }));
    await screen.findByText("Текст модели про заявку.");

    expect(api.fetchNarrative).toHaveBeenCalledTimes(1);
  });

  it("пока лист закрыт, ввод не вызывает модель", async () => {
    const api = setupDetails();
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    await typeQuantity("100");
    await screen.findByText(/издержки/, {}, { timeout: 3000 });

    expect(api.fetchNarrative).not.toHaveBeenCalled();
    expect(api.fetchInvestigation).not.toHaveBeenCalled();
  });
});

describe("экран заявки: ошибки полей", () => {
  function setupQuiet() {
    const api = {
      listAccounts: vi.fn().mockResolvedValue([ACCOUNT]),
      postOrder: vi.fn(),
      fetchNarrative: vi.fn(),
      fetchInvestigation: vi.fn(),
    };
    const liveApi = { postCheck: vi.fn().mockResolvedValue(checkFixture) };
    render(<OrderScreen api={api} liveApi={liveApi} />);
    return { api, liveApi };
  }

  it("неверное количество объясняется у поля, а не молча блокирует кнопку", async () => {
    const { liveApi } = setupQuiet();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Счёт" })).toBeInTheDocument());
    await chooseSber();

    await typeQuantity("0");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Количество — целое число лотов, не меньше одного.");
    expect(screen.getByLabelText("Количество")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Количество")).toHaveAccessibleDescription(
      "Количество — целое число лотов, не меньше одного.",
    );
    expect(screen.getByTestId("order-cta")).toBeDisabled();
    expect(screen.getByTestId("order-cta").parentElement).toHaveTextContent(/Количество — целое число лотов/);
    // Неверную форму даже не отправляем на проверку.
    expect(liveApi.postCheck).not.toHaveBeenCalled();
  });

  it("лимитная заявка без цены просит цену у поля", async () => {
    setupQuiet();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Тип заявки" })).toBeInTheDocument());

    await chooseOrderType("Лимитная заявка");
    await userEvent.type(screen.getByLabelText("Купить не дороже"), "абв");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Цена — положительное число, не больше четырёх знаков.");
    expect(screen.getByLabelText("Купить не дороже")).toHaveAttribute("aria-invalid", "true");
  });
});

describe("экран заявки: продажа", () => {
  it("направление переключается, продажа доходит до проверки и до кнопки", async () => {
    const api = {
      listAccounts: vi.fn().mockResolvedValue([ACCOUNT]),
      postOrder: vi.fn(),
      fetchNarrative: vi.fn(),
      fetchInvestigation: vi.fn(),
    };
    const postCheck = vi.fn().mockResolvedValue(checkFixture);
    render(<OrderScreen api={api} liveApi={{ postCheck }} />);
    await waitFor(() => expect(screen.getByRole("group", { name: "Направление" })).toBeInTheDocument());
    await chooseSber();

    const switcher = screen.getByRole("group", { name: "Направление" });
    expect(within(switcher).getByRole("button", { name: "Купить" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await userEvent.click(within(switcher).getByRole("button", { name: "Продать" }));

    expect(within(switcher).getByRole("button", { name: "Продать" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    // Заголовок шапки следует за направлением, как в их экране.
    expect(screen.getByText("Продажа")).toBeInTheDocument();

    await typeQuantity("100");
    await waitFor(() => expect(postCheck).toHaveBeenCalled(), { timeout: 3000 });

    const body = postCheck.mock.calls[0][0] as { direction: string; instrument: { ticker: string; classCode: string } };
    expect(body.direction).toBe("sell");
    // Бумага уходит в проверку с тикером и классом из карточки, а не из заглушки.
    expect(body.instrument).toEqual({ ticker: "SBER", classCode: "TQBR" });
    expect(screen.getByTestId("order-cta")).toHaveTextContent("Продать");
  });
});

describe("экран заявки: сумма заявки", () => {
  function setupPlate(overrides: Partial<typeof checkFixture>) {
    const api = {
      listAccounts: vi.fn().mockResolvedValue([ACCOUNT]),
      postOrder: vi.fn(),
      fetchNarrative: vi.fn(),
      fetchInvestigation: vi.fn(),
    };
    render(
      <OrderScreen
        api={api}
        liveApi={{
          postCheck: vi.fn().mockResolvedValue(
            checkForSber((overrides.instrument ?? {}) as Partial<typeof checkFixture.instrument>),
          ),
        }}
      />,
    );
  }

  it("лот для суммы берётся из карточки, а не из ответа проверки", async () => {
    // Проверка успела сказать про лот 1, карточка выбранной бумаги — про 10:
    // сумма заявки идёт за карточкой. 87,625 ₽ × 100 лотов × 10 = 87 625 ₽.
    setupPlate({ instrument: { ...checkFixture.instrument, lotSize: 1 } });
    await waitFor(() => expect(screen.getByLabelText("Количество")).toBeInTheDocument());
    await chooseSber();

    await typeQuantity("100");

    const pill = await screen.findByTestId("notional-pill", {}, { timeout: 3000 });
    expect(pill).toHaveTextContent(/87 625 ₽/);
    expect(pill).toHaveTextContent(/за 100 лотов/);
  });

  it("считает по цене середины, как бэкенд, даже когда у лимита свой предел", async () => {
    // Середина 87,625 ₽ × 100 лотов × 10 бумаг в лоте = 87 625 ₽.
    setupPlate({ instrument: { ...checkFixture.instrument, lotSize: 10 } });
    await waitFor(() => expect(screen.getByLabelText("Количество")).toBeInTheDocument());
    await chooseSber();

    await typeQuantity("100");

    const pill = await screen.findByTestId("notional-pill", {}, { timeout: 3000 });
    expect(pill).toHaveTextContent(/87 625 ₽/);
    expect(pill).toHaveTextContent(/за 100 лотов/);
  });
});
