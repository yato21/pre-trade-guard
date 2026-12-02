import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import StatusBadge from "./StatusBadge";

describe("StatusBadge", () => {
  it("info использует только нейтральную i", () => {
    const { container } = render(<StatusBadge tone="info" />);

    expect(container.querySelector(".check-card__status-sign")).toHaveTextContent("i");
    expect(container).not.toHaveTextContent("!");
    expect(screen.getByText("внимание")).toBeInTheDocument();
  });

  it("восклицательный знак остаётся только у warning и critical", () => {
    const { rerender } = render(<StatusBadge tone="warning" />);
    expect(screen.getByText("!")).toBeInTheDocument();

    rerender(<StatusBadge tone="critical" />);
    expect(screen.getByText("!")).toBeInTheDocument();

    rerender(<StatusBadge tone="ok" />);
    expect(screen.queryByText("!")).not.toBeInTheDocument();
    expect(screen.getByText("✓")).toBeInTheDocument();
  });
});
