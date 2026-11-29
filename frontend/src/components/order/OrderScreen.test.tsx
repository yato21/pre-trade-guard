import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../../api/client";
import type { LiveHintApi } from "../../hooks/useLiveHint";
import { checkFixture } from "../../test/fixtures/check";
import OrderScreen from "./OrderScreen";

const ACCOUNT = { id: "acc-1", name: "Брокерский", type: "BROKER", status: "OPEN" };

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

async function typeQuantity(value: string) {
  await userEvent.type(screen.getByLabelText("Количество"), value);
}

/** Тип заявки выбирается списком: открыть пилюлю и нажать пункт. */
async function chooseOrderType(label: string) {
  await userEvent.click(screen.getByRole("combobox", { name: "Тип заявки" }));
  await userEvent.click(screen.getByRole("option", { name: label }));
}

describe("экран заявки: состояния подсказки", () => {
  it("отказ квалификации: строка объясняет причину, кнопка открывает разбор", async () => {
    const api = setup(
      vi.fn().mockRejectedValue(new ApiError("QUALIFICATION_RESTRICTED", "Нужна квалификация.", 403)),
    );
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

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
    const api = setup(
      vi.fn().mockResolvedValue({
        ...checkFixture,
        instrument: { ...checkFixture.instrument, lotSize: 10, price: "88" },
      }),
    );
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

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

    const body = postCheck.mock.calls[0][0] as { direction: string };
    expect(body.direction).toBe("sell");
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
        liveApi={{ postCheck: vi.fn().mockResolvedValue({ ...checkFixture, ...overrides }) }}
      />,
    );
  }

  it("без размера лота суммы не показывает", async () => {
    setupPlate({ instrument: { ...checkFixture.instrument, lotSize: 0 } });
    await waitFor(() => expect(screen.getByLabelText("Количество")).toBeInTheDocument());

    await typeQuantity("100");

    await waitFor(() => expect(screen.getByTestId("order-cta")).toHaveTextContent("Купить"));
    expect(screen.queryByTestId("notional-pill")).toBeNull();
  });

  it("считает по цене середины, как бэкенд, даже когда у лимита свой предел", async () => {
    // Середина 87,625 ₽ × 100 лотов × 10 бумаг в лоте = 87 625 ₽.
    setupPlate({ instrument: { ...checkFixture.instrument, lotSize: 10 } });
    await waitFor(() => expect(screen.getByLabelText("Количество")).toBeInTheDocument());

    await typeQuantity("100");

    const pill = await screen.findByTestId("notional-pill", {}, { timeout: 3000 });
    expect(pill).toHaveTextContent(/87 625 ₽/);
    expect(pill).toHaveTextContent(/за 100 лотов/);
  });
});
