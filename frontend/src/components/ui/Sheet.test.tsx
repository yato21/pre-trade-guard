import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import Sheet from "./Sheet";

function mockViewport(panel: boolean) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: panel,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  })) as unknown as typeof window.matchMedia;
}


/** В jsdom нет PointerEvent: собираем событие нужного типа из MouseEvent, у него clientY настоящий. */
function drag(target: HTMLElement, type: string, clientY: number) {
  fireEvent(target, new MouseEvent(type, { bubbles: true, clientY }));
}

afterEach(() => {
  document.body.style.overflow = "";
  // @ts-expect-error в jsdom медиазапроса нет: убираем подмену после теста
  delete window.matchMedia;
});

describe("лист подсказки", () => {
  it("закрытый лист ничего не рисует", () => {
    mockViewport(false);
    render(
      <Sheet open={false} onClose={() => {}} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );

    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("открытый лист — диалог с подписью и содержимым", () => {
    mockViewport(false);
    render(
      <Sheet open onClose={() => {}} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAccessibleName("Подсказка");
    expect(screen.getByText("Содержимое")).toBeInTheDocument();
  });

  it("Escape закрывает", () => {
    mockViewport(false);
    const onClose = vi.fn();
    render(
      <Sheet open onClose={onClose} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );

    fireEvent.keyDown(document, { key: "Escape" });

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("клик по затемнению закрывает", () => {
    mockViewport(false);
    const onClose = vi.fn();
    render(
      <Sheet open onClose={onClose} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );

    fireEvent.click(screen.getByTestId("sheet-scrim"));

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("до 1024 — ручка, от 1024 — крестик", () => {
    mockViewport(false);
    const { unmount } = render(
      <Sheet open onClose={() => {}} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );
    expect(screen.getByTestId("sheet-grip")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Закрыть" })).toBeNull();
    unmount();

    mockViewport(true);
    render(
      <Sheet open onClose={() => {}} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );
    expect(screen.getByRole("button", { name: "Закрыть" })).toBeInTheDocument();
    expect(screen.queryByTestId("sheet-grip")).toBeNull();
  });

  it("крестик закрывает панель", () => {
    mockViewport(true);
    const onClose = vi.fn();
    render(
      <Sheet open onClose={onClose} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Закрыть" }));

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("свайп вниз по ручке закрывает, короткий жест — нет", () => {
    mockViewport(false);
    const onClose = vi.fn();
    render(
      <Sheet open onClose={onClose} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );
    const grip = screen.getByTestId("sheet-grip");

    drag(grip, "pointerdown", 100);
    drag(grip, "pointermove", 150);
    drag(grip, "pointerup", 150);
    expect(onClose).not.toHaveBeenCalled();

    drag(grip, "pointerdown", 100);
    drag(grip, "pointermove", 260);
    drag(grip, "pointerup", 260);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("держит прокрутку фона и возвращает её после закрытия", () => {
    mockViewport(false);
    const { unmount } = render(
      <Sheet open onClose={() => {}} label="Подсказка">
        <p>Содержимое</p>
      </Sheet>,
    );
    expect(document.body.style.overflow).toBe("hidden");

    unmount();

    expect(document.body.style.overflow).toBe("");
  });

  it("возвращает фокус на элемент, который открыл лист", () => {
    mockViewport(false);
    render(<button type="button">Открыть</button>);
    const opener = screen.getByRole("button", { name: "Открыть" });
    opener.focus();

    const { unmount } = render(
      <Sheet open onClose={() => {}} label="Подсказка">
        <button type="button">Внутри</button>
      </Sheet>,
    );
    unmount();

    expect(document.activeElement).toBe(opener);
  });

  it("Tab не уходит из диалога", () => {
    mockViewport(true);
    render(
      <Sheet open onClose={() => {}} label="Подсказка">
        <button type="button">Первый</button>
        <button type="button">Последний</button>
      </Sheet>,
    );
    const dialog = screen.getByRole("dialog");
    const last = screen.getByRole("button", { name: "Последний" });
    last.focus();

    fireEvent.keyDown(document, { key: "Tab" });

    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(document.activeElement).not.toBe(last);
  });
});
