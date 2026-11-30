import { checkFixture } from "@/test/fixtures/check";
import { checkFor, GAZP_CARD, SBER_CARD } from "@/test/fixtures/instruments";
import { describe, expect, it } from "vitest";

import { type CheckResponse } from "@/api/types";
import { checkBelongsToCard, instrumentView } from "./instrument";

/**
 * Гвард «чужая бумага» и вид бумаги: до партии 4 чистки они проверялись только
 * косвенно — через OrderScreen. Здесь — прямые юнит-тесты обоих исходов и обеих
 * веток (uid и запасное сравнение тикер+класс).
 */

describe("checkBelongsToCard", () => {
  it("сверяет бумагу по uid", () => {
    expect(checkBelongsToCard(checkFor(SBER_CARD), SBER_CARD)).toBe(true);
    expect(checkBelongsToCard(checkFor(GAZP_CARD), SBER_CARD)).toBe(false);
  });

  it("без uid сверяет тикер и класс без учёта регистра", () => {
    const check = (ticker: string, classCode: string): CheckResponse => ({
      ...checkFixture,
      instrument: { ...checkFixture.instrument, instrumentUid: "", ticker, classCode },
    });

    expect(checkBelongsToCard(check("sber", "tqbr"), SBER_CARD)).toBe(true);
    expect(checkBelongsToCard(check("GAZP", "TQBR"), SBER_CARD)).toBe(false);
    expect(checkBelongsToCard(check("SBER", "TQTF"), SBER_CARD)).toBe(false);
  });

  it("uid карточки без uid проверки тоже уходит на запасное сравнение", () => {
    const noUidCard = { ...SBER_CARD, instrumentUid: "" };
    expect(checkBelongsToCard(checkFor(SBER_CARD), noUidCard)).toBe(true);
    expect(checkBelongsToCard(checkFor(GAZP_CARD), noUidCard)).toBe(false);
  });

  it("null с любой стороны — не своя бумага", () => {
    expect(checkBelongsToCard(null, SBER_CARD)).toBe(false);
    expect(checkBelongsToCard(checkFor(SBER_CARD), null)).toBe(false);
    expect(checkBelongsToCard(null, null)).toBe(false);
  });
});

describe("instrumentView", () => {
  it("имя, лот и валюту берёт из карточки, цену — из своей проверки", () => {
    expect(instrumentView(SBER_CARD, checkFor(SBER_CARD))).toEqual({
      ticker: "SBER",
      name: "Сбербанк",
      price: "87.625",
      currency: "RUB",
      lotSize: 10,
    });
  });

  it("чужую проверку не пускает в цену, а лот и валюту оставляет карточкиными", () => {
    const view = instrumentView(SBER_CARD, checkFor(GAZP_CARD));

    expect(view.ticker).toBe("SBER");
    expect(view.price).toBeNull();
    expect(view.lotSize).toBe(10);
    expect(view.currency).toBe("RUB");
  });

  it("без карточки падает на данные проверки, а без проверки — на пустое", () => {
    expect(instrumentView(null, checkFixture)).toEqual({
      ticker: "RNFT",
      name: "",
      price: null,
      currency: "RUB",
      lotSize: 1,
    });
    expect(instrumentView(null, null)).toEqual({
      ticker: "",
      name: "",
      price: null,
      currency: "rub",
      lotSize: null,
    });
  });
});

describe("checkBelongsToCard: живые формы идентификаторов", () => {
  it("каталожный GUID и TICKER_CLASSCODE из проверки — одна и та же бумага", () => {
    // Живой случай: каталог отдаёт uid 02cfdf61-…, /check — SBER_TQBR.
    // Именно это расхождение делало лист последствий пустым при живых числах.
    const card = { ...SBER_CARD, instrumentUid: "02cfdf61-6298-4c0f-a9ca-9cabc82afaf3" };
    const check = checkFor(card);

    expect(checkBelongsToCard(check, card)).toBe(true);
  });

  it("другая бумага того же режима не проходит", () => {
    const card = { ...SBER_CARD };
    const base = checkFor(card);
    // checkFor подставляет бумагу из карточки, поэтому чужой тикер задаём поверх.
    const check = { ...base, instrument: { ...base.instrument, ticker: "GAZP" } };

    expect(checkBelongsToCard(check, card)).toBe(false);
  });

  it("без тикера сравнивает uid", () => {
    const card = { ...SBER_CARD, ticker: "" };
    const base = checkFor(card);
    const check = { ...base, instrument: { ...base.instrument, ticker: "", classCode: "" } };

    expect(checkBelongsToCard(check, card)).toBe(true);
  });
});
