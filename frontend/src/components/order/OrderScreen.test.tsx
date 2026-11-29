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
