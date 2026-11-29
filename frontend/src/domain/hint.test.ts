import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/client";
import { type CheckResponse, type Severity } from "@/api/types";
import { BLOCKED_TEXT, blockedReason, hintFromCheck, hintFromError, isAborted } from "./hint";

function flag(severity: Severity) {
  return { id: "slippage" as const, severity, values: {}, sources: [], estimated: false };
}

function check(severities: Severity[]): CheckResponse {
  return {
    contractVersion: 1,
    requestId: "r-1",
    flags: severities.map(flag),
  } as unknown as CheckResponse;
}

describe("состояние подсказки", () => {
  it("спокойный ответ даёт ok", () => {
    expect(hintFromCheck(check(["ok", "info"]))).toMatchObject({ kind: "ready", level: "ok" });
  });

  it("флаг внимания даёт warn", () => {
    expect(hintFromCheck(check(["ok", "warning"]))).toMatchObject({ kind: "ready", level: "warn" });
  });

  it("отказ квалификации — своя причина, без чисел", () => {
    const hint = hintFromError(new ApiError("QUALIFICATION_RESTRICTED", "Нужна квалификация.", 403));
    expect(hint).toMatchObject({ kind: "blocked", reason: "qualification" });
    expect(BLOCKED_TEXT.qualification).not.toMatch(/\d/);
  });

  it("непроверенный профиль — своя причина", () => {
    expect(hintFromError(new ApiError("MCP_TIMEOUT", "Профиль не ответил.", 504))).toMatchObject({
      kind: "blocked",
      reason: "profile",
    });
  });

  it("сетевой сбой — ошибка, а не отказ", () => {
    expect(hintFromError(new ApiError("NETWORK", "Сервер недоступен.", 0))).toMatchObject({
      kind: "error",
      message: "Сервер недоступен.",
    });
  });

  it("отмена отличается от ошибки", () => {
    expect(isAborted(new ApiError("ABORTED", "Запрос отменён.", 0))).toBe(true);
    expect(isAborted(new ApiError("NETWORK", "Сервер недоступен.", 0))).toBe(false);
    expect(blockedReason(new ApiError("ABORTED", "Запрос отменён.", 0))).toBeNull();
  });
});
