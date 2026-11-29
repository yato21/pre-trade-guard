import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, fetchInstrument, listAccounts, listInstruments, postCheck, postOrder } from "./client";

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

  it("передаёт сигнал отмены в fetch", async () => {
    const controller = new AbortController();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(checkResponse), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await postCheck(
      {
        accountId: "acc-1",
        instrument: { ticker: "RNFT", classCode: "TQBR" },
        direction: "buy",
        quantity: 1,
        orderType: "market",
      },
      { signal: controller.signal },
    );

    const [, init] = fetchMock.mock.calls[0];
    expect(init.signal).toBe(controller.signal);
  });

  it("отмена — отдельный код, а не сетевая ошибка", async () => {
    const controller = new AbortController();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((_url: string, init: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init.signal?.addEventListener("abort", () =>
            reject(new DOMException("The operation was aborted.", "AbortError")),
          );
        }),
      ),
    );

    const pending = postCheck(
      {
        accountId: "acc-1",
        instrument: { ticker: "RNFT", classCode: "TQBR" },
        direction: "buy",
        quantity: 1,
        orderType: "market",
      },
      { signal: controller.signal },
    );
    controller.abort();

    await expect(pending).rejects.toMatchObject({ code: "ABORTED", status: 0 });
  });
});

describe("api client: сессия журнала", () => {
  it("присылает идентификатор сессии в заголовке", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(checkResponse), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await postCheck({
      accountId: "acc-1",
      instrument: { ticker: "RNFT", classCode: "TQBR" },
      direction: "buy",
      quantity: 1,
      orderType: "market",
    });

    const [, init] = fetchMock.mock.calls[0];
    expect(init.headers["X-Session-Id"]).toBeTruthy();
  });

  it("отправляет событие журнала на маршрут событий", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ recorded: true, sessionId: "s-1", seq: 2 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const { postJournalEvent } = await import("./client");
    const result = await postJournalEvent({
      step: "alternative_applied",
      action: "применена альтернатива",
      before: { price: "300.15" },
      after: { price: "300.10" },
    });

    const [path, init] = fetchMock.mock.calls[0];
    expect(path).toBe("/v1/journal/events");
    expect(JSON.parse(init.body as string).step).toBe("alternative_applied");
    expect(result.recorded).toBe(true);
  });
});

describe("каталог инструментов", () => {
  it("поиск собирает запрос со строкой, классами и пределом", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ contractVersion: 1, items: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await listInstruments({ query: " сбер ", kinds: ["share", "bond"], limit: 5 });

    const [path] = fetchMock.mock.calls[0];
    expect(path).toBe("/v1/instruments?query=%D1%81%D0%B1%D0%B5%D1%80&kinds=share&kinds=bond&limit=5");
  });

  it("пустой запрос — это избранное: параметров нет", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ contractVersion: 1, items: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await listInstruments();

    expect(fetchMock.mock.calls[0][0]).toBe("/v1/instruments");
  });

  it("карточка запрашивается по uid, uid кодируется", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ contractVersion: 1, instrument: {} }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await fetchInstrument("uid/с пробелом");

    expect(fetchMock.mock.calls[0][0]).toBe("/v1/instruments/uid%2F%D1%81%20%D0%BF%D1%80%D0%BE%D0%B1%D0%B5%D0%BB%D0%BE%D0%BC");
  });

  it("429 каталога несёт код и секунды из Retry-After", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ error: { code: "INSTRUMENTS_BUDGET_EXHAUSTED", message: "Бюджет исчерпан." } }),
          { status: 429, headers: { "Content-Type": "application/json", "Retry-After": "12" } },
        ),
      ),
    );

    const error = await listInstruments({ query: "sber" }).catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("INSTRUMENTS_BUDGET_EXHAUSTED");
    expect((error as ApiError).retryAfter).toBe(12);
  });
});
