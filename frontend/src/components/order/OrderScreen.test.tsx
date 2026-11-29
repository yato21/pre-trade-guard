import { render, screen, waitFor } from "@testing-library/react";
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

describe("экран заявки: состояния подсказки", () => {
  it("отказ квалификации: строка объясняет причину, кнопка выключена", async () => {
    const api = setup(
      vi.fn().mockRejectedValue(new ApiError("QUALIFICATION_RESTRICTED", "Нужна квалификация.", 403)),
    );
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    await typeQuantity("10");

    expect(
      await screen.findByText("Проверка не выполнена", {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    const cta = screen.getByTestId("order-cta");
    expect(cta).toBeDisabled();
    expect(cta).toHaveTextContent("Проверить не удалось");
    expect(screen.getByText(/Нужна подтверждённая квалификация/)).toBeInTheDocument();
  });

  it("непроверенный профиль объясняется отдельно", async () => {
    const api = setup(
      vi.fn().mockRejectedValue(new ApiError("MCP_TIMEOUT", "Профиль не ответил.", 504)),
    );
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    await typeQuantity("10");

    expect(await screen.findByText(/Профиль счёта не получен/, {}, { timeout: 3000 })).toBeInTheDocument();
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

    await userEvent.selectOptions(screen.getByLabelText("Тип заявки"), "limit");

    expect(screen.getByLabelText("Купить не дороже")).toBeInTheDocument();
  });

  it("рыночная заявка цены не просит", async () => {
    const api = setup(vi.fn().mockResolvedValue(checkFixture));
    await waitFor(() => expect(api.listAccounts).toHaveBeenCalled());

    expect(screen.queryByLabelText("Купить не дороже")).toBeNull();
    expect(screen.getByText("По рынку")).toBeInTheDocument();
  });
});
