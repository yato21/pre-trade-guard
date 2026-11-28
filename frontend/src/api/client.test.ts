import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, listAccounts, postCheck, postOrder } from "./client";

const checkResponse = { contractVersion: 1, requestId: "r", flags: [] };

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api client", () => {
  it("posts check and returns the contract", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(checkResponse), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await postCheck({
      accountId: "acc-1",
      instrument: { ticker: "RNFT", classCode: "TQBR" },
      direction: "buy",
      quantity: 1,
      orderType: "market",
    });

    expect(result.requestId).toBe("r");
    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe("/v1/check");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string).instrument.ticker).toBe("RNFT");
  });

  it("maps 422 envelope to ApiError with code", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ error: { code: "PRICE_OUT_OF_BOUNDS", message: "Цена вне коридора." } }), {
          status: 422,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(postOrder({} as never)).rejects.toMatchObject({
      code: "PRICE_OUT_OF_BOUNDS",
      status: 422,
    });
  });

  it("maps 409 rejection to ApiError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ error: { code: "ORDER_REJECTED", message: "Брокер отклонил заявку." } }), {
          status: 409,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(postOrder({} as never)).rejects.toBeInstanceOf(ApiError);
  });

  it("reports network failure without leaking internals", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("failed to fetch")));

    await expect(listAccounts()).rejects.toMatchObject({ code: "NETWORK", status: 0 });
  });
});
