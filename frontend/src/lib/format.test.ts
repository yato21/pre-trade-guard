import { describe, expect, it } from "vitest";

import { formatLots } from "./format";

describe("formatLots: склонение лотов", () => {
  it("один лот — именительный единственного числа", () => {
    expect(formatLots(1)).toBe("1 лот");
    expect(formatLots(21)).toBe("21 лот");
    expect(formatLots(101)).toBe("101 лот");
  });

  it("два, три, четыре — родительный единственного", () => {
    expect(formatLots(2)).toBe("2 лота");
    expect(formatLots(3)).toBe("3 лота");
    expect(formatLots(4)).toBe("4 лота");
    expect(formatLots(22)).toBe("22 лота");
  });

  it("пять и больше — родительный множественного", () => {
    expect(formatLots(5)).toBe("5 лотов");
    expect(formatLots(10)).toBe("10 лотов");
    expect(formatLots(100)).toBe("100 лотов");
  });

  it("одиннадцать-четырнадцать — исключение, множественное", () => {
    expect(formatLots(11)).toBe("11 лотов");
    expect(formatLots(12)).toBe("12 лотов");
    expect(formatLots(13)).toBe("13 лотов");
    expect(formatLots(14)).toBe("14 лотов");
    expect(formatLots(111)).toBe("111 лотов");
  });

  it("ноль лотов", () => {
    expect(formatLots(0)).toBe("0 лотов");
  });

  it("знак числа склонение не меняет", () => {
    expect(formatLots(-1)).toBe("-1 лот");
    expect(formatLots(-3)).toBe("-3 лота");
    expect(formatLots(-11)).toBe("-11 лотов");
  });
});
