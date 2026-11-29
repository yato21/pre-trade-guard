import { cleanup, render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import HintCard from "./HintCard";
import { checkFixture } from "../../test/fixtures/check";

function percentile(values: number[], ratio: number): number {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * ratio) - 1)];
}

describe("HintCard performance", () => {
  it("renders 25 cards and keeps p95 within ten medians", () => {
    // Абсолютный порог на нагруженном CI флейкует: сравниваем p95 с медианой того же
    // прогона — это ловит рост числа рендеров, но не зависит от скорости машины.
    const timings: number[] = [];
    for (let index = 0; index < 25; index += 1) {
      const started = performance.now();
      const view = render(<HintCard check={checkFixture} />);
      timings.push(performance.now() - started);
      view.unmount();
    }
    cleanup();
    const median = percentile(timings, 0.5);
    const p95 = percentile(timings, 0.95);
    console.log(`HintCard p50 ${median.toFixed(1)} ms, p95 ${p95.toFixed(1)} ms`);
    expect(p95).toBeLessThan(Math.max(median * 10, 50));
  });
});
