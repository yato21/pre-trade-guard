import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import type { CheckResponse } from "../api/types";
import { accountLabel, buildCheckRequest, useCheckFlow, validateForm } from "./useCheckFlow";

const check = { contractVersion: 1, requestId: "r", flags: [], warnings: [] } as unknown as CheckResponse;

function api(overrides: Record<string, unknown> = {}) {
  return {
    listAccounts: vi.fn().mockResolvedValue([{ id: "acc-1", name: "Брокерский", type: "BROKER", status: "OPEN" }]),
    postCheck: vi.fn().mockResolvedValue(check),
    postOrder: vi.fn().mockResolvedValue({ orderId: "ord-1", status: "NEW" }),
    ...overrides,
  };
}

describe("useCheckFlow", () => {
  it("loads accounts and picks the first one", async () => {
    const client = api();
    const { result } = renderHook(() => useCheckFlow(client));

    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    expect(result.current.accounts).toHaveLength(1);
    expect(result.current.form.ticker).toBe("RNFT");
  });

  it("runs a check and moves to checked", async () => {
    const client = api();
    const { result } = renderHook(() => useCheckFlow(client));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

    await act(() => result.current.runCheck());

    expect(client.postCheck).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("checked");
    expect(result.current.check).toBe(check);
  });

  it("marks the card stale after a field change", async () => {
    const client = api();
    const { result } = renderHook(() => useCheckFlow(client));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    await act(() => result.current.runCheck());

    act(() => result.current.setField({ quantity: 20 }));

    expect(result.current.status).toBe("stale");
  });

  it("applies an alternative price and re-checks without sending", async () => {
    const client = api();
    const { result } = renderHook(() => useCheckFlow(client));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

    await act(() => result.current.applyAlternative("87.6"));

    expect(result.current.form.price).toBe("87.6");
    expect(result.current.form.orderType).toBe("limit");
    expect(client.postCheck).toHaveBeenCalledTimes(1);
    expect(client.postOrder).not.toHaveBeenCalled();
    expect(result.current.status).toBe("checked");
  });

  it("sends only in checked state and stores the order", async () => {
    const client = api();
    const { result } = renderHook(() => useCheckFlow(client));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

    await act(() => result.current.send());
    expect(client.postOrder).not.toHaveBeenCalled();

    await act(() => result.current.runCheck());
    await act(() => result.current.send());

    expect(client.postOrder).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("sent");
    expect(result.current.order?.orderId).toBe("ord-1");
  });

  it("keeps the card and exposes a rejection code", async () => {
    const client = api({
      postOrder: vi.fn().mockRejectedValue(new ApiError("ORDER_REJECTED", "Брокер отклонил заявку.", 409)),
    });
    const { result } = renderHook(() => useCheckFlow(client));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    await act(() => result.current.runCheck());

    await act(() => result.current.send());

    expect(result.current.status).toBe("error");
    expect(result.current.error?.code).toBe("ORDER_REJECTED");
    expect(result.current.check).toBe(check);
  });

  it("reports a network failure and allows retry", async () => {
    const failing = vi.fn().mockRejectedValue(new ApiError("NETWORK", "Сервер проверки недоступен.", 0));
    const client = api({ postCheck: failing });
    const { result } = renderHook(() => useCheckFlow(client));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

    await act(() => result.current.runCheck());
    expect(result.current.error?.code).toBe("NETWORK");

    failing.mockResolvedValue(check);
    await act(() => result.current.retry());
    expect(result.current.status).toBe("checked");
  });
});

describe("account labels", () => {
  it("replaces the broker enum with a human label", () => {
    expect(accountLabel({ id: "a", name: "ACCOUNT_TYPE_TINKOFF", type: "ACCOUNT_TYPE_TINKOFF", status: "OPEN" })).toBe(
      "Брокерский счёт",
    );
    expect(accountLabel({ id: "a", name: "Мой счёт", type: "ACCOUNT_TYPE_TINKOFF_IIS", status: "OPEN" })).toBe("ИИС");
  });
});

describe("form validation", () => {
  const base = {
    ticker: "RNFT",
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

  it("builds a contract request with classCode from the ticker", () => {
    const request = buildCheckRequest({ ...base, ticker: "sber", classCode: "" });

    expect(request.instrument).toEqual({ ticker: "SBER", classCode: "TQBR" });
    expect(request.quantity).toBe(1);
    expect("price" in request).toBe(false);
  });
});
