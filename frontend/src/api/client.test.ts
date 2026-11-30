import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, fetchInstrument, fetchNarrative, listAccounts, listInstruments, postCheck, postOrder, streamInvestigation, streamNarrative } from "./client";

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

  it("шлёт идентификатор запроса и проверки для сквозной корреляции", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(checkResponse), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await fetchNarrative(
      {
        accountId: "acc-1",
        instrument: { ticker: "RNFT", classCode: "TQBR" },
        direction: "buy",
        quantity: 1,
        orderType: "market",
      },
      { checkId: "check-42" },
    );

    const [, init] = fetchMock.mock.calls[0];
    const headers = init.headers as Record<string, string>;
    expect(headers["X-Request-Id"]).toMatch(/[\w-]{8,}/);
    expect(headers["X-Check-Id"]).toBe("check-42");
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

/** Ответ-поток: SSE-события, как их отдаёт `/v1/check/narrative/stream`. */
function sseResponse(blocks: string[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      const encoder = new TextEncoder();
      for (const block of blocks) {
        controller.enqueue(encoder.encode(block));
      }
      controller.close();
    },
  });
  return { ok: true, status: 200, body } as unknown as Response;
}

const narrativeDone = {
  contractVersion: 1,
  requestId: "n-1",
  text: "Текст целиком.",
  degraded: false,
  sources: [],
};

describe("поток текста карточки", () => {
  it("отдаёт дельты по мере прихода и финальный ответ из done", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sseResponse([
          'event: delta\ndata: {"text": "Первый "}\n\n',
          'event: delta\ndata: {"text": "кусок."}\n\n',
          `event: done\ndata: ${JSON.stringify(narrativeDone)}\n\n`,
        ]),
      ),
    );
    const pieces: string[] = [];

    const result = await streamNarrative({} as never, { onDelta: (text) => pieces.push(text) });

    expect(pieces).toEqual(["Первый ", "кусок."]);
    expect(result.text).toBe("Текст целиком.");
    expect(result.requestId).toBe("n-1");
  });

  it("ошибка в потоке приходит конвертом, а не обрывом", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sseResponse(['event: error\ndata: {"code": "MCP_TIMEOUT", "message": "Модель не ответила."}\n\n']),
      ),
    );

    await expect(streamNarrative({} as never)).rejects.toMatchObject({ code: "MCP_TIMEOUT" });
  });

  it("без потока сигнализирует STREAM_UNAVAILABLE, чтобы экран ушёл на JSON-путь", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 503 } as unknown as Response));

    await expect(streamNarrative({} as never)).rejects.toMatchObject({ code: "STREAM_UNAVAILABLE" });
  });

  it("обрыв потока без done — ошибка, а не пустой текст", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse(['event: delta\ndata: {"text": "начало"}\n\n'])));

    await expect(streamNarrative({} as never)).rejects.toBeInstanceOf(ApiError);
  });
});

describe("поток объяснения аномалий", () => {
  it("отдаёт дельты и финальный ответ", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sseResponse([
          'event: delta\ndata: {"text": "Сначала "}\n\n',
          'event: delta\ndata: {"text": "объяснение."}\n\n',
          `event: done\ndata: ${JSON.stringify({ contractVersion: 1, requestId: "i-1", anomalies: [], facts: [], text: "Сначала объяснение.", degraded: false, sources: [] })}\n\n`,
        ]),
      ),
    );
    const pieces: string[] = [];

    const result = await streamInvestigation({} as never, { onDelta: (text) => pieces.push(text) });

    expect(pieces).toEqual(["Сначала ", "объяснение."]);
    expect(result.text).toBe("Сначала объяснение.");
  });
});
