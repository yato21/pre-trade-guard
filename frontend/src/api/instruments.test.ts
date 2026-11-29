import { describe, expect, it } from "vitest";

import { DEFAULT_TICKER, TICKERS, classCodeFor } from "./instruments";

describe("заглушка списка бумаг до C-024", () => {
  it("класс бумаги находится без учёта регистра", () => {
    expect(classCodeFor("rnft")).toBe("TQBR");
    expect(classCodeFor(" SBER ")).toBe("TQBR");
  });

  it("неизвестная бумага не даёт класс, его подставит форма", () => {
    expect(classCodeFor("XXXX")).toBeUndefined();
  });

  it("бумага по умолчанию есть в списке", () => {
    expect(TICKERS.map((item) => item.ticker)).toContain(DEFAULT_TICKER);
  });
});
