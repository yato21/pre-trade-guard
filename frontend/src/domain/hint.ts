import { ApiError } from "@/api/client";
import { type CheckResponse } from "@/api/types";
import { BLOCKED_TEXT } from "@/lib/labels";

/**
 * Состояние подсказки на экране заявки. Отдельно от потока проверки: `stale`
 * здесь нет — при живом пересчёте цифры всегда свежие, а прошлый ответ
 * остаётся только как «предыдущий», чтобы строка не мигала пустотой.
 */
export type HintState =
  | { readonly kind: "idle" }
  | { readonly kind: "checking" }
  | { readonly kind: "ready"; readonly level: "ok" | "warn"; readonly check: CheckResponse }
  | { readonly kind: "blocked"; readonly reason: HintBlockedReason; readonly message: string }
  | { readonly kind: "error"; readonly message: string };

/** Причина отказа: непроверенный профиль и непроверенная квалификация — разные факты (ADR-0026). */
export type HintBlockedReason = "profile" | "qualification";

/** Тексты отказа живут в словаре; домен их только реэкспортирует для прежних импортов. */
export { BLOCKED_LINE_TEXT, BLOCKED_TEXT } from "@/lib/labels";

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

/**
 * Уровень строки: предупреждение — если флаг требует внимания или проверка нашла аномалию.
 *
 * Аномалии учитываются наравне с флагами: близкое событие по бумаге приходит аномалией
 * `near_event` (warning в пределах трёх дней, info в пределах горизонта), и раньше строка
 * подсвечивалась только за счёт флага издержек. Теперь флаг издержек говорит об издержках,
 * а событие не теряется на живой строке (нашло ревью правки).
 */
export function hintLevel(check: CheckResponse): "ok" | "warn" {
  const flagged = check.flags.some((flag) => flag.severity === "warning");
  // Любая аномалия тяжелее «к сведению» — повод для внимания, а близкое событие важно
  // на любом уровне: в пределах горизонта оно приходит как info (нашло повторное ревью).
  const anomalous = (check.anomalies ?? []).some(
    (anomaly) => anomaly.severity !== "info" || anomaly.kind === "near_event",
  );
  return flagged || anomalous ? "warn" : "ok";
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
