import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import WarningsSection from "./WarningsSection";

describe("секция предупреждений", () => {
  it("постоянные оговорки движка уходят в сноску, а не в список предупреждений", () => {
    render(
      <WarningsSection
        warnings={[
          "Сектор бумаги не получен: доля сектора не рассчитана.",
          "Вероятность исполнения — верхняя граница: позиция в очереди не моделируется.",
          "Категория риска клиента не определена: запас и достаточность — оценка по наибольшей ставке long.",
        ]}
      />,
    );

    const list = screen.getByRole("list");
    expect(within(list).getByText("Сектор бумаги не получен: доля сектора не рассчитана.")).toBeInTheDocument();
    // Оговорки не в списке предупреждений, а в сноске под карточкой.
    expect(within(list).queryByText(/Вероятность исполнения/)).not.toBeInTheDocument();
    expect(screen.getByText(/Постоянные оговорки/)).toBeInTheDocument();
    expect(screen.getByText(/оценка по наибольшей ставке/)).toBeInTheDocument();
  });

  it("если кроме оговорок предупреждений нет, списка не показываем", () => {
    render(<WarningsSection warnings={["Вероятность исполнения — верхняя граница: не моделируется."]} />);

    expect(screen.queryByText("Проверки")).not.toBeInTheDocument();
    expect(screen.getByText(/Постоянные оговорки/)).toBeInTheDocument();
  });
});
