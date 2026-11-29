import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { type RequestOptions, ApiError } from "@/api/client";
import { type CheckRequest } from "@/api/types";
import { useLiveHint } from "./useLiveHint";

const body = (quantity: number): CheckRequest => ({
  accountId: "acc-1",
  instrument: { ticker: "SBER", classCode: "TQBR" },
  direction: "buy",
  quantity,
  orderType: "market",
});

const okCheck = { contractVersion: 1, requestId: "r-1", flags: [] };

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("живая подсказка", () => {
  it("считает через 400 мс после последнего ввода", async () => {
    const api = { postCheck: vi.fn().mockResolvedValue(okCheck) };
    const { rerender } = renderHook(
      ({ req }: { req: CheckRequest | null }) => useLiveHint(req, { api }),
      { initialProps: { req: body(10) } },
    );

    await tick(200);
    rerender({ req: body(20) });
    await tick(200);
    rerender({ req: body(30) });
    await tick(399);

    expect(api.postCheck).not.toHaveBeenCalled();

    await tick(1);
    expect(api.postCheck).toHaveBeenCalledTimes(1);
    expect((api.postCheck.mock.calls[0][0] as CheckRequest).quantity).toBe(30);
  });

  it("не чаще одного запроса в две секунды", async () => {
    const api = { postCheck: vi.fn().mockResolvedValue(okCheck) };
    const { rerender } = renderHook(
      ({ req }: { req: CheckRequest | null }) => useLiveHint(req, { api }),
      { initialProps: { req: body(10) } },
    );

    await tick(400);
    expect(api.postCheck).toHaveBeenCalledTimes(1);

    rerender({ req: body(20) });
    await tick(500);
    expect(api.postCheck).toHaveBeenCalledTimes(1);

    await tick(1500);
    expect(api.postCheck).toHaveBeenCalledTimes(2);
  });

  it("отменяет предыдущий запрос, когда ввод меняется", async () => {
    const signals: AbortSignal[] = [];
    const api = {
      postCheck: vi.fn((_body: CheckRequest, options?: RequestOptions) => {
        signals.push(options!.signal!);
        return new Promise<never>(() => {});
      }),
    };
    const { rerender } = renderHook(
      ({ req }: { req: CheckRequest | null }) => useLiveHint(req, { api }),
      { initialProps: { req: body(10) } },
    );

    await tick(400);
    expect(signals).toHaveLength(1);
    expect(signals[0].aborted).toBe(false);

    rerender({ req: body(20) });
    await tick(1);
    expect(signals[0].aborted).toBe(true);
  });

  it("размонтирование отменяет запрос и снимает таймер", async () => {
    const signals: AbortSignal[] = [];
    const api = {
      postCheck: vi.fn((_body: CheckRequest, options?: RequestOptions) => {
        signals.push(options!.signal!);
        return new Promise<never>(() => {});
      }),
    };
    const { unmount } = renderHook(
      ({ req }: { req: CheckRequest | null }) => useLiveHint(req, { api }),
      { initialProps: { req: body(10) } },
    );

    await tick(400);
    expect(signals).toHaveLength(1);
    expect(signals[0].aborted).toBe(false);

    unmount();
    expect(signals[0].aborted).toBe(true);
    // таймер дебаунса снят вместе с хуком, значит после размонтирования запросов не будет
    expect(vi.getTimerCount()).toBe(0);
  });

  it("отмена не показывается ошибкой", async () => {
    const api = {
      postCheck: vi.fn(
        (_body: CheckRequest, options?: RequestOptions) =>
          new Promise<never>((_resolve, reject) => {
            options!.signal!.addEventListener("abort", () =>
              reject(new ApiError("ABORTED", "Запрос отменён.", 0)),
            );
          }),
      ),
    };
    const { result, rerender } = renderHook(
      ({ req }: { req: CheckRequest | null }) => useLiveHint(req, { api }),
      { initialProps: { req: body(10) } },
    );

    await tick(400);
    expect(result.current.hint.kind).toBe("checking");

    rerender({ req: body(20) });
    await tick(500);
    expect(result.current.hint.kind).toBe("checking");
  });

  it("отказ квалификации — blocked с причиной", async () => {
    const api = {
      postCheck: vi.fn().mockRejectedValue(new ApiError("QUALIFICATION_RESTRICTED", "Нужна квалификация.", 403)),
    };
    const { result } = renderHook(() => useLiveHint(body(10), { api }));

    await tick(400);

    expect(result.current.hint).toMatchObject({ kind: "blocked", reason: "qualification" });
    if (result.current.hint.kind === "blocked") {
      expect(result.current.hint.message).not.toMatch(/\d/);
    }
  });

  it("непроверенный профиль — blocked по профилю", async () => {
    const api = { postCheck: vi.fn().mockRejectedValue(new ApiError("MCP_TIMEOUT", "Профиль не ответил.", 504)) };
    const { result } = renderHook(() => useLiveHint(body(10), { api }));

    await tick(400);

    expect(result.current.hint).toMatchObject({ kind: "blocked", reason: "profile" });
  });

  it("пустая форма — пустое состояние и ни одного запроса", async () => {
    const api = { postCheck: vi.fn() };
    const { result } = renderHook(() => useLiveHint(null, { api }));

    await tick(2000);

    expect(api.postCheck).not.toHaveBeenCalled();
    expect(result.current.hint.kind).toBe("idle");
  });

  it("ручной повтор считает сразу, но интервал соблюдает", async () => {
    const api = { postCheck: vi.fn().mockResolvedValue(okCheck) };
    const { result } = renderHook(() => useLiveHint(body(10), { api }));

    await tick(400);
    expect(api.postCheck).toHaveBeenCalledTimes(1);

    act(() => result.current.refresh());
    await tick(100);
    expect(api.postCheck).toHaveBeenCalledTimes(1);

    await tick(2000);
    expect(api.postCheck).toHaveBeenCalledTimes(2);
  });

  it("после успешного ответа отдаёт уровень строки", async () => {
    const api = { postCheck: vi.fn().mockResolvedValue(okCheck) };
    const { result } = renderHook(() => useLiveHint(body(10), { api }));

    await tick(400);

    expect(result.current.hint).toMatchObject({ kind: "ready", level: "ok" });
    expect(result.current.check).toBe(okCheck);
  });
});
