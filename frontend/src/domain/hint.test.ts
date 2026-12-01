import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/client";
import { type AnomalyRecord, type CheckResponse, type Severity } from "@/api/types";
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

describe("уровень строки и аномалии", () => {
  function withAnomalies(
    severities: Severity[],
    anomalies: Array<{ kind: string; severity: AnomalyRecord["severity"] }>,
  ) {
    return {
      contractVersion: 1,
      requestId: "r-1",
      flags: severities.map(flag),
      anomalies: anomalies.map((anomaly, index) => ({
        kind: anomaly.kind,
        severity: anomaly.severity,
        message: "сообщение",
        actual: index,
        threshold: index + 1,
      })),
    } as unknown as CheckResponse;
  }

  it("аномалия предупреждения подсвечивает строку, даже если флаги спокойны", () => {
    const payload = withAnomalies(["ok", "ok"], [{ kind: "spread_skew", severity: "warning" }]);
    expect(hintFromCheck(payload)).toMatchObject({ kind: "ready", level: "warn" });
  });

  it("близкое событие уровня «к сведению» тоже подсвечивает строку", () => {
    // Флаг издержек больше не поднимается из-за события; сигнал даёт аномалия near_event,
    // и в пределах горизонта она приходит как info — строка обязана это заметить.
    const payload = withAnomalies(["ok", "ok"], [{ kind: "near_event", severity: "info" }]);
    expect(hintFromCheck(payload)).toMatchObject({ kind: "ready", level: "warn" });
  });

  it("аномалии «к сведению» другого рода строку не тревожат", () => {
    const payload = withAnomalies(["ok", "ok"], [{ kind: "price_move", severity: "info" }]);
    expect(hintFromCheck(payload)).toMatchObject({ kind: "ready", level: "ok" });
  });
});

describe("уровень строки и критическая аномалия", () => {
  function criticalCheck() {
    return {
      contractVersion: 1,
      requestId: "r-1",
      flags: [
        { id: "slippage" as const, severity: "info" as const, values: {}, sources: [], estimated: false },
        { id: "concentration" as const, severity: "ok" as const, values: {}, sources: [], estimated: false },
      ],
      anomalies: [
        { kind: "spread_skew", severity: "critical", message: "спред", actual: 10, threshold: 3 },
      ],
    } as unknown as CheckResponse;
  }

  it("критическая аномалия при спокойных флагах даёт «внимание»", () => {
    expect(hintFromCheck(criticalCheck())).toMatchObject({ kind: "ready", level: "warn" });
  });
});
