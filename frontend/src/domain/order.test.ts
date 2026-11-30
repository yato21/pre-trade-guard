import { describe, expect, it } from "vitest";

import { buildCheckRequest, validateForm } from "@/domain/order";

describe("form validation", () => {
  const base = {
    ticker: "SBER",
    classCode: "TQBR",
    accountId: "acc-1",
    direction: "buy" as const,
    orderType: "market" as const,
    quantity: 1,
    price: "",
  };

  it("requires a whole number of lots", () => {
    expect(validateForm({ ...base, quantity: "" }).quantity).toBeTruthy();
    expect(validateForm({ ...base, quantity: 1.5 }).quantity).toBeTruthy();
    expect(validateForm({ ...base, quantity: 2 }).quantity).toBeUndefined();
  });

  it("requires a price only for a limit order", () => {
    expect(validateForm({ ...base, orderType: "limit" }).price).toBeTruthy();
    expect(validateForm({ ...base, orderType: "limit", price: "87.6" }).price).toBeUndefined();
    expect(validateForm({ ...base, orderType: "bestprice", price: "" }).price).toBeUndefined();
  });

  it("requires a paper: the screen doesn't choose one for the client", () => {
    expect(validateForm({ ...base, ticker: "" }).ticker).toBeTruthy();
    expect(validateForm({ ...base, ticker: "SBER" }).ticker).toBeUndefined();
  });

  it("builds a contract request with the class of the chosen paper", () => {
    const request = buildCheckRequest({ ...base, ticker: "sber", classCode: "tqbr" });

    expect(request.instrument).toEqual({ ticker: "SBER", classCode: "TQBR" });
    expect(request.quantity).toBe(1);
    expect("price" in request).toBe(false);
  });
});
