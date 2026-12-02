import { describe, expect, it } from "vitest";

import {
  bps,
  formatTime,
  pluralRu,
  currencySign,
  currencyUnit,
  formatCoverageShort,
  formatLots,
  formatPercentValue,
  formatShortDate,
  money,
  price,
  priceWithCurrency,
  rub,
} from "./format";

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

/** Intl в разных сборках Node ставит то обычный, то неразрывный пробел — сравниваем нормализованно. */
const plain = (value: string) => value.replace(/\u00a0|\u202f/g, " ");

describe("format: деньги, проценты и валюта", () => {
  it("рубли без копеек, цена с копейками", () => {
    expect(plain(rub(1499))).toBe("1 499 ₽");
    expect(plain(rub("1498.65"))).toBe("1 499 ₽");
    expect(plain(price(87.631))).toBe("87,63");
    expect(plain(price("87.6"))).toBe("87,60");
  });

  it("деньги из ответа сохраняют копейки без обязательных нулей", () => {
    expect(plain(money("1498.65"))).toBe("1 498,65 ₽");
    expect(plain(money(240000))).toBe("240 000 ₽");
    expect(plain(money(-18000))).toBe("-18 000 ₽");
    expect(plain(money(0))).toBe("0 ₽");
    expect(plain(money("64.53"))).toBe("64,53 ₽");
    expect(plain(priceWithCurrency("87.6"))).toBe("87,60 ₽");
  });

  it("базисные пункты — два знака", () => {
    expect(bps(5.2)).toBe("5,20 б.п.");
    expect(bps(0)).toBe("0,00 б.п.");
  });

  it("проценты: живая строка округляет вниз", () => {
    expect(formatCoverageShort(0.424)).toBe("42 %");
    expect(formatPercentValue(18.4)).toBe("18,4 %");
  });

  it("валюта: карточка сохраняет код как есть, цена заявки поднимает регистр", () => {
    expect(currencyUnit("rub")).toBe("₽");
    expect(currencyUnit("usd")).toBe("usd");
    expect(currencySign("rub")).toBe("₽");
    expect(currencySign("usd")).toBe("USD");
  });
});

describe("склонение по числу (pluralRu)", () => {
  const LOTS = ["лот", "лота", "лотов"] as const;

  it("один — первая форма, два-четыре — вторая, остальное — третья", () => {
    expect(pluralRu(1, LOTS)).toBe("лот");
    expect(pluralRu(21, LOTS)).toBe("лот");
    expect(pluralRu(2, LOTS)).toBe("лота");
    expect(pluralRu(4, LOTS)).toBe("лота");
    expect(pluralRu(5, LOTS)).toBe("лотов");
    expect(pluralRu(0, LOTS)).toBe("лотов");
  });

  it("одиннадцать-четырнадцать — исключение", () => {
    expect(pluralRu(11, LOTS)).toBe("лотов");
    expect(pluralRu(12, LOTS)).toBe("лотов");
    expect(pluralRu(14, LOTS)).toBe("лотов");
    expect(pluralRu(111, LOTS)).toBe("лотов");
  });
});

describe("дата, время и знак отклонения", () => {
  it("короткая дата для строки риска — «день.месяц»", () => {
    expect(formatShortDate("2026-12-08")).toBe("08.12");
    expect(formatShortDate(null)).toBe("—");
    expect(formatShortDate("2026-12")).toBe("2026-12");
  });

  it("время факта — часы и минуты, неразбираемая дата — пустая строка", () => {
    expect(formatTime("2026-11-17T12:50:00")).toBe("12:50");
    expect(formatTime("2026-11-17T09:05:00")).toBe("09:05");
    expect(formatTime("не дата")).toBe("");
  });
});
