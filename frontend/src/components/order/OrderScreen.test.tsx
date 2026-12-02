import { checkFixture } from "@/test/fixtures/check";
import { checkFor, ACCOUNT, GAZP, GAZP_CARD, SBER, SBER_CARD } from "@/test/fixtures/instruments";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { type CheckRequest, type CheckResponse } from "@/api/types";
import { type CheckApi } from "@/hooks/useCheckFlow";
import { type LiveHintApi } from "@/hooks/useLiveHint";
import { priceWithCurrency } from "@/lib/format";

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

const checkForSber = (
  instrument: Partial<typeof checkFixture.instrument> = {},
): typeof checkFixture =>
  // Переопределить можно лот и прочее, но бумагу — нет: проверка идёт про выбранную.
  checkFor(SBER_CARD, { instrument: { ...checkFixture.instrument, ...instrument } });

beforeEach(() => {
  listInstruments.mockReset().mockResolvedValue({ contractVersion: 1, items: [SBER] });
  fetchInstrument.mockReset().mockResolvedValue({ contractVersion: 1, instrument: SBER_CARD });
});

/** Единственная точка сборки мока клиента: раньше setup/setupDetails/setupQuiet/setupPlate. */
function makeApi(overrides: Partial<CheckApi> = {}): Partial<CheckApi> {
  return {
    listAccounts: vi.fn().mockResolvedValue([ACCOUNT]),
    postOrder: vi.fn(),
    fetchNarrative: vi.fn(),
    fetchInvestigation: vi.fn(),
    ...overrides,
  };
}

/** Единственная точка рендера: api собирается makeApi, живая проверка — через postCheck. */
function renderScreen(
  options: { api?: Partial<CheckApi>; postCheck?: LiveHintApi["postCheck"] } = {},
): { api: Partial<CheckApi>; postCheck: LiveHintApi["postCheck"] } {
  const api = makeApi(options.api);
  const postCheck = options.postCheck ?? vi.fn();
  render(<OrderScreen api={api} liveApi={{ postCheck }} />);
  return { api, postCheck };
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
    const { api } = renderScreen();
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    const cta = screen.getByTestId("order-cta");
    expect(cta).toBeDisabled();
    expect(cta).toHaveTextContent("Купить");
    expect(cta.parentElement).toHaveTextContent("Выберите бумагу — без неё заявку не проверить");
    expect(screen.getByRole("button", { name: "Выбрать бумагу" })).toBeInTheDocument();
    expect(screen.queryByTestId("notional-pill")).toBeNull();
  });

  it("шапка показывает имя бумаги из карточки, а тикер остаётся подписью", async () => {
    renderScreen();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Счёт" })).toBeInTheDocument());

    await chooseSber();

    expect(screen.getByText("Сбербанк")).toBeInTheDocument();
    expect(screen.getByText("SBER")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Бумага: Сбербанк" })).toBeInTheDocument();
  });

  it("сумма заявки считается сразу после выбора бумаги: лот из карточки, до проверки", async () => {
    // Проверка не отвечает: сумма не должна её ждать.
    const { api } = renderScreen({
      postCheck: vi.fn().mockImplementation(() => new Promise<never>(() => undefined)),
    });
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
    const { api, postCheck } = renderScreen();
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
    const { api } = renderScreen({
      postCheck: vi
        .fn()
        .mockRejectedValue(new ApiError("QUALIFICATION_RESTRICTED", "Нужна квалификация.", 403)),
    });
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
    const { api } = renderScreen({
      postCheck: vi.fn().mockRejectedValue(new ApiError("MCP_TIMEOUT", "Профиль не ответил.", 504)),
    });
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

  it("сетевой сбой даёт повтор, а не отказ", async () => {
    const { api } = renderScreen({
      postCheck: vi.fn().mockRejectedValue(new ApiError("NETWORK", "Сервер недоступен.", 0)),
    });
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    await typeQuantity("10");

    expect(await screen.findByText("Проверка не удалась", {}, { timeout: 3000 })).toBeInTheDocument();
    const cta = screen.getByTestId("order-cta");
    // Проверка не удалась, но покупку не блокируем: кнопка прямо говорит, что заявка уйдёт
    // без нашей проверки (её перепроверит брокер) — так просил владелец.
    // Сбой проверки — справочное событие: кнопка остаётся действием пользователя, но живой.
    expect(cta).toBeEnabled();
    expect(cta).toHaveTextContent("Купить");
  });

  it("поле цены есть только у лимитной заявки", async () => {
    const { api } = renderScreen({ postCheck: vi.fn().mockResolvedValue(checkFixture) });
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    // Рыночная (по умолчанию) и лучшая цена блока цены не показывают — как в оригинале.
    expect(screen.queryByLabelText("Купить не дороже")).toBeNull();
    await chooseOrderType("Лучшая цена");
    expect(screen.queryByLabelText("Купить не дороже")).toBeNull();

    await chooseOrderType("Лимитная заявка");
    expect(screen.getByLabelText("Купить не дороже")).toBeInTheDocument();
  });
});

describe("экран заявки: детали листа по требованию", () => {
  const narrative = {
    contractVersion: 1,
    requestId: "n-1",
    text: "Текст модели про заявку.",
    degraded: false,
    sources: [],
  };
  const investigation = {
    contractVersion: 1,
    requestId: "i-1",
    anomalies: [],
    facts: [],
    text: "",
    degraded: false,
    sources: [],
  };

  it("лист, открытый до ответа, наполняется сам и повторно текст не запрашивает", async () => {
    const { api, postCheck } = renderScreen({
      api: {
        fetchNarrative: vi.fn().mockResolvedValue(narrative),
        fetchInvestigation: vi.fn().mockResolvedValue(investigation),
      },
      postCheck: vi.fn().mockResolvedValue(checkForSber()),
    });
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    // Открываем лист заранее: проверки ещё нет, значит и чисел, и текста тоже.
    await userEvent.click(screen.getByRole("button", { name: /Проверка/ }));
    expect(await screen.findByRole("dialog", { name: "Последствия заявки" })).toBeInTheDocument();
    expect(api.fetchNarrative).not.toHaveBeenCalled();

    await typeQuantity("100");

    expect(await screen.findByText("Текст модели про заявку.", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(api.fetchNarrative).toHaveBeenCalledTimes(1);
    expect(postCheck).toHaveBeenCalledTimes(1);

    // В jsdom лист нижний: закрываем затемнением, как это делает клиент, и открываем снова.
    await userEvent.click(screen.getByTestId("sheet-scrim"));
    await userEvent.click(screen.getByRole("button", { name: /Проверка/ }));
    await screen.findByText("Текст модели про заявку.");

    // Повторное открытие не запрашивает текст заново.
    expect(api.fetchNarrative).toHaveBeenCalledTimes(1);
  });

  it("пока лист закрыт, ввод не вызывает модель", async () => {
    const { api } = renderScreen({
      api: {
        fetchNarrative: vi.fn().mockResolvedValue(narrative),
        fetchInvestigation: vi.fn().mockResolvedValue(investigation),
      },
      postCheck: vi.fn().mockResolvedValue(checkForSber()),
    });
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());
    await chooseSber();

    await typeQuantity("100");
    await screen.findByText(/издержки/, {}, { timeout: 3000 });

    expect(api.fetchNarrative).not.toHaveBeenCalled();
    expect(api.fetchInvestigation).not.toHaveBeenCalled();
  });
});

describe("экран заявки: смена бумаги", () => {
  it("чужие числа и текст не доживают до новой бумаги, а новая проверка приносит свои", async () => {
    const sber = checkForSber({ lotSize: 10 });
    const gazp = checkFor(GAZP_CARD, {
      execution: {
        ...checkFixture.execution,
        asIs: { ...checkFixture.execution.asIs, vwap: "131.4" },
      },
    });
    let resolveGazp: ((value: CheckResponse) => void) | undefined;
    const postCheck = vi.fn((body: CheckRequest) => {
      if (body.instrument.ticker === "GAZP") {
        return new Promise<CheckResponse>((resolve) => {
          resolveGazp = resolve;
        });
      }
      return Promise.resolve(sber);
    });
    const api = makeApi({
      fetchNarrative: vi.fn((body: CheckRequest) =>
        Promise.resolve({
          contractVersion: 1,
          requestId: "n-1",
          text: `Текст про ${body.instrument.ticker}.`,
          degraded: false,
          sources: [],
        }),
      ),
      fetchInvestigation: vi.fn().mockResolvedValue({
        contractVersion: 1,
        requestId: "i-1",
        anomalies: [],
        facts: [],
        text: "",
        degraded: false,
        sources: [],
      }),
    });
    listInstruments.mockResolvedValue({ contractVersion: 1, items: [SBER, GAZP] });
    fetchInstrument.mockImplementation((uid: string) =>
      Promise.resolve({
        contractVersion: 1,
        instrument: uid === GAZP_CARD.instrumentUid ? GAZP_CARD : SBER_CARD,
      }),
    );

    render(<OrderScreen api={api} liveApi={{ postCheck }} />);
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Счёт" })).toBeInTheDocument());

    // 1. Проверка SBER дошла, лист открыт: его числа и текст — про SBER.
    await chooseSber();
    await typeQuantity("100");
    await waitFor(() => expect(postCheck).toHaveBeenCalled(), { timeout: 3000 });
    await userEvent.click(screen.getByRole("button", { name: "Проверка" }));
    const sheet = await screen.findByRole("dialog", { name: "Последствия заявки" });
    expect(await within(sheet).findByText(priceWithCurrency(sber.execution.asIs.vwap, "₽"), {}, { timeout: 3000 })).toBeInTheDocument();
    expect(await within(sheet).findByText("Текст про SBER.")).toBeInTheDocument();

    // 2. Переключаем бумагу: ответ GAZP ещё в полёте, и старый ответ не должен дожить.
    await userEvent.click(screen.getByRole("button", { name: "Бумага: Сбербанк" }));
    await userEvent.click(await screen.findByRole("option", { name: /Газпром/ }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Бумага: Газпром" })).toBeInTheDocument(),
    );

    // Шапка: новая бумага без чисел прежней. Лист: пусто — ни чисел, ни текста SBER.
    expect(screen.queryByText(/87,63/)).toBeNull();
    expect(within(sheet).queryByText("SBER")).toBeNull();
    expect(within(sheet).queryByText(sber.execution.asIs.vwap)).toBeNull();
    expect(within(sheet).queryByText(/Предел/)).toBeNull();
    expect(within(sheet).queryByText("Текст про SBER.")).toBeNull();

    // 3. Проверка новой бумаги дошла — появляются только её числа и текст.
    await waitFor(
      () =>
        expect(
          postCheck.mock.calls.some(([body]) => body.instrument.ticker === "GAZP"),
        ).toBe(true),
      { timeout: 3000 },
    );
    await act(async () => {
      resolveGazp?.(gazp);
    });

    expect(await within(sheet).findByText(priceWithCurrency(gazp.execution.asIs.vwap, "₽"), {}, { timeout: 3000 })).toBeInTheDocument();
    expect(await within(sheet).findByText("Текст про GAZP.")).toBeInTheDocument();
    expect(within(sheet).queryByText("Текст про SBER.")).toBeNull();
    expect(screen.getByRole("button", { name: "Бумага: Газпром" })).toBeInTheDocument();
  });
});

describe("экран заявки: ошибки полей", () => {
  it("неверное количество объясняется у поля, а не молча блокирует кнопку", async () => {
    const { postCheck } = renderScreen({ postCheck: vi.fn().mockResolvedValue(checkForSber()) });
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
    expect(postCheck).not.toHaveBeenCalled();
  });

  it("лимитная заявка без цены просит цену у поля", async () => {
    renderScreen({ postCheck: vi.fn().mockResolvedValue(checkForSber()) });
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
    const postCheck = vi.fn().mockResolvedValue(checkFixture);
    renderScreen({ postCheck });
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
  it("цена середины приоритетнее лимита, а лот берётся из карточки", async () => {
    // Проверка успела сказать про лот 1, карточка выбранной бумаги — про 10:
    // сумма идёт за карточкой. Цена — середина 87,625 ₽, а не предел заявки 88 ₽:
    // 87,625 ₽ × 100 лотов × 10 бумаг в лоте = 87 625 ₽.
    renderScreen({ postCheck: vi.fn().mockResolvedValue(checkForSber({ lotSize: 1 })) });
    await waitFor(() => expect(screen.getByLabelText("Количество")).toBeInTheDocument());
    await chooseSber();
    await chooseOrderType("Лимитная заявка");
    await userEvent.type(screen.getByLabelText("Купить не дороже"), "88");

    await typeQuantity("100");

    const pill = await screen.findByTestId("notional-pill");
    await waitFor(() => expect(pill).toHaveTextContent(/87 625 ₽/), { timeout: 3000 });
    expect(pill).toHaveTextContent(/за 100 лотов/);
    // Ни лот из ответа проверки (8 763 ₽), ни предел заявки (88 000 ₽) в сумму не попадают.
    expect(pill).not.toHaveTextContent(/8 763 ₽/);
    expect(pill).not.toHaveTextContent(/88 000 ₽/);
    expect(screen.queryByText(/шт/)).toBeNull();
  });
});

describe("экран заявки: единица количества", () => {
  it("единица «лот» — отдельный блок 60×56, а не часть поля", () => {
    renderScreen();

    const unit = screen.getByTestId("quantity-unit");
    expect(unit).toHaveTextContent("лот");
    expect(unit).toHaveClass("h-field", "w-unit", "rounded-field");
  });
});
