import { ApiError } from "../api/client";
import type { CheckResponse } from "../api/types";

/**
 * Состояние подсказки на экране заявки. Отдельно от потока проверки: `stale`
 * здесь нет — при живом пересчёте цифры всегда свежие, а прошлый ответ
 * остаётся только как «предыдущий», чтобы строка не мигала пустотой.
 */
export type HintState =
  | { readonly kind: "idle" }
  | { readonly kind: "checking"; readonly previous: CheckResponse | null }
  | { readonly kind: "ready"; readonly level: "ok" | "warn"; readonly check: CheckResponse }
  | { readonly kind: "blocked"; readonly reason: HintBlockedReason; readonly message: string }
  | { readonly kind: "error"; readonly message: string };

/** Причина отказа: непроверенный профиль и непроверенная квалификация — разные факты (ADR-0026). */
export type HintBlockedReason = "profile" | "qualification";

export const BLOCKED_TEXT: Record<HintBlockedReason, string> = {
  profile:
    "Профиль счёта не ответил, поэтому проверить заявку нельзя: без него не понять, что вам можно торговать. Повторите проверку.",
  qualification:
    "Бумага требует подтверждённой квалификации, а её статус не проверен. Заявку не считаем, пока статус не подтвердится.",
};

/** Короткий текст для живой строки: подробное объяснение живёт в листе. */
export const BLOCKED_LINE_TEXT: Record<HintBlockedReason, string> = {
  profile: "Профиль счёта не получен: квалификация не проверена. Расчёт не показываем.",
  qualification: "Бумага недоступна: нужна квалификация инвестора. Расчёт не показываем.",
};

/** Код отмены: не ошибка экрана, а следствие нового ввода. */
export function isAborted(error: unknown): boolean {
  return error instanceof ApiError && error.code === "ABORTED";
}

export function blockedReason(error: unknown): HintBlockedReason | null {
  if (!(error instanceof ApiError)) {
    return null;
  }
  if (error.code === "QUALIFICATION_RESTRICTED") {
    return "qualification";
  }
  // Профиль не ответил за свой предел: гейт закрыт, чисел не показываем (C-022).
  if (error.code === "MCP_TIMEOUT") {
    return "profile";
  }
  return null;
}

/** Уровень строки: предупреждение — если хотя бы один флаг требует внимания. */
export function hintLevel(check: CheckResponse): "ok" | "warn" {
  return check.flags.some((flag) => flag.severity === "warning") ? "warn" : "ok";
}

export function hintFromCheck(check: CheckResponse): HintState {
  return { kind: "ready", level: hintLevel(check), check };
}

export function hintFromError(error: unknown): HintState {
  const reason = blockedReason(error);
  if (reason) {
    return { kind: "blocked", reason, message: BLOCKED_TEXT[reason] };
  }
  const message =
    error instanceof ApiError ? error.message : "Проверка не удалась. Попробуйте ещё раз.";
  return { kind: "error", message };
}
