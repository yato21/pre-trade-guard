import { cleanup, render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import CheckCard from "../components/CheckCard";
import { checkFixture } from "../test/fixtures/check";

function percentile(values: number[], ratio: number): number {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * ratio) - 1)];
}

describe("CheckCard performance", () => {
  it("renders 25 cards and keeps p95 under 2000 ms", () => {
    const timings: number[] = [];
    for (let index = 0; index < 25; index += 1) {
      const started = performance.now();
      const view = render(<CheckCard check={checkFixture} />);
      timings.push(performance.now() - started);
      view.unmount();
    }
    cleanup();
    const p95 = percentile(timings, 0.95);
    console.log(`CheckCard p50 ${percentile(timings, 0.5).toFixed(1)} ms, p95 ${p95.toFixed(1)} ms`);
    expect(p95).toBeLessThan(2000);
  });
});
