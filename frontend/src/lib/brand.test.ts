import { describe, expect, it } from "vitest";

import { brandColors, logoText } from "./brand";

const TICKERS = [
  "RNFT", "SBER", "SBERP", "GAZP", "LKOH", "AFLT", "SIZ6", "VTBR", "YDEX", "T",
  "MTSS", "AFKS", "MAGN", "PLZL", "ROSN", "NVTK", "GMKN", "CHMF", "NLMK", "POLY",
];

describe("цвет бумаги выводится из тикера", () => {
  it("одинаковый тикер даёт одинаковый цвет", () => {
    expect(brandColors("SBER")).toEqual(brandColors("SBER"));
    expect(brandColors("RNFT")).toEqual(brandColors("RNFT"));
  });

  it("регистр и пробелы не влияют", () => {
    expect(brandColors(" sber ")).toEqual(brandColors("SBER"));
  });

  it("пустой тикер даёт нейтральный фон, а не ошибку", () => {
    expect(brandColors("")).toEqual(["#12233a", "#060d16"]);
    expect(brandColors("   ")).toEqual(brandColors(""));
  });

  it("цвета распределяются, а не сваливаются в один", () => {
    const used = new Set(TICKERS.map((ticker) => brandColors(ticker)[0]));
    // Замер на этом списке: заняты все двенадцать цветов палитры. Порог ниже фактического,
    // чтобы тест не ломался от смены палитры, но ловил вырождение в один цвет.
    expect(used.size).toBeGreaterThanOrEqual(6);
  });
});

describe("логотип-заглушка", () => {
  it("берёт первые две буквы тикера", () => {
    expect(logoText("SBER")).toBe("SB");
    expect(logoText(" ydEX ")).toBe("YD");
    expect(logoText("T")).toBe("T");
  });
});
