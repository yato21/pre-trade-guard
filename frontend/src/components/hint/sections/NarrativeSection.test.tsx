import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { type NarrativeResponse } from "@/api/types";

import NarrativeSection from "./NarrativeSection";

const narrative = (overrides: Partial<NarrativeResponse> = {}): NarrativeResponse => ({
  contractVersion: 1,
  requestId: "n-1",
  text: "",
  degraded: false,
  sources: [],
  ...overrides,
});

describe("секция текста карточки", () => {
  it("показывает частичный текст, пока идёт генерация", () => {
    render(<NarrativeSection narrative={narrative({ text: "Начало текста" })} loading />);

    expect(screen.getByText("Начало текста")).toBeInTheDocument();
    expect(screen.queryByText("Текст готовится...")).not.toBeInTheDocument();
  });

  it("объясняет, почему текст собран кодом, а не моделью", () => {
    render(
      <NarrativeSection
        narrative={narrative({ text: "Шаблон", degraded: true, reason: "model:LLMTimeout" })}
        loading={false}
      />,
    );

    expect(screen.getByText(/модель не ответила/)).toBeInTheDocument();
  });

  it("пустое состояние: область остаётся и честно говорит, что пояснения нет", () => {
    render(<NarrativeSection narrative={null} loading={false} />);

    expect(screen.getByRole("region", { name: "Что это значит" })).toHaveTextContent("Пояснение ещё не получено");
  });
});
