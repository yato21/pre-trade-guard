import { checkFixture } from "@/test/fixtures/check";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { type HintState, BLOCKED_LINE_TEXT } from "@/domain/hint";
import LiveHintLine from "./LiveHintLine";


function renderLine(hint: HintState, quantity = 500) {
  const onOpen = vi.fn();
  const onRetry = vi.fn();
  const view = render(
    <LiveHintLine hint={hint} quantity={quantity} onOpen={onOpen} onRetry={onRetry} />,
  );
  return { ...view, onOpen, onRetry };
}

const partial = {
  ...checkFixture,
  execution: {
    ...checkFixture.execution,
    asIs: { ...checkFixture.execution.asIs, coverage: 0.42, filledLots: 42 },
  },
};

describe("живая строка: состояния", () => {
  it("пустое состояние просит количество и ничего не считает", () => {
    renderLine({ kind: "idle" });
    expect(screen.getByText(/Введите количество/)).toBeInTheDocument();
    expect(screen.queryByText(/издержки/)).toBeNull();
  });

  it("на пересчёте просит подождать", () => {
    renderLine({ kind: "checking" });
    expect(screen.getByText(/Считаем по свежему стакану/)).toBeInTheDocument();
  });

  it("полное исполнение показывает издержки одной строкой и «Что это значит»", async () => {
    const { onOpen } = renderLine({ kind: "ready", level: "ok", check: checkFixture });

    expect(screen.getByText(/Исполнится целиком/)).toBeInTheDocument();
    expect(screen.getByText(/издержки/)).toBeInTheDocument();
    expect(screen.getByText(/34,20 б.п./)).toBeInTheDocument();

    await userEvent.click(screen.getByTestId("live-hint"));
    expect(onOpen).toHaveBeenCalled();
  });

  it("частичное исполнение объясняет очередь лотами и зовёт разобрать", () => {
    renderLine({ kind: "ready", level: "warn", check: partial });

    expect(screen.getByText(/42 % исполнения/)).toBeInTheDocument();
    expect(screen.getByText(/42 из 500 лотов/)).toBeInTheDocument();
    expect(screen.getByText("Разобрать ›")).toBeInTheDocument();
  });

  it("предупреждение без недолива показывает доли портфеля и сектора", () => {
    renderLine({ kind: "ready", level: "warn", check: checkFixture });

    expect(screen.getByText(/100 % исполнения/)).toBeInTheDocument();
    expect(screen.getByText(/18,4 %/)).toBeInTheDocument();
    expect(screen.getByText(/32,1 %/)).toBeInTheDocument();
  });

  it("сектор больше портфеля называется словами, без сырого процента", () => {
    const sectorHeavy = {
      ...checkFixture,
      flags: checkFixture.flags.map((flag) =>
        flag.id === "concentration"
          ? { ...flag, values: { shareAfter: 40.5, sectorAfter: 420.7 } }
          : flag,
      ),
    };

    renderLine({ kind: "ready", level: "warn", check: sectorHeavy });

    expect(screen.getByText(/сектор больше портфеля/)).toBeInTheDocument();
    expect(screen.queryByText(/420/)).toBeNull();
  });

  it("отказ объясняет причину без чисел и одним действием", () => {
    renderLine({ kind: "blocked", reason: "profile", message: BLOCKED_LINE_TEXT.profile });
    expect(screen.getByText(/Профиль счёта не получен/)).toBeInTheDocument();
    expect(screen.getByText("Подробнее ›")).toBeInTheDocument();
    expect(screen.queryByText(/₽/)).toBeNull();

    cleanup();
    renderLine({ kind: "blocked", reason: "qualification", message: BLOCKED_LINE_TEXT.qualification });
    expect(screen.getByText(/нужна квалификация инвестора/)).toBeInTheDocument();
    expect(screen.queryByText(/Профиль счёта не получен/)).toBeNull();
  });

  it("сбой даёт повтор, а не отказ", async () => {
    const { onRetry } = renderLine({ kind: "error", message: "Сервер недоступен." });

    expect(screen.getByText("Проверка не удалась")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("live-hint"));
    expect(onRetry).toHaveBeenCalled();
  });
});
