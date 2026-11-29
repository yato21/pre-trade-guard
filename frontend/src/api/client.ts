import { type InstrumentCardResponse, type InstrumentKind, type InstrumentsResponse, type InvestigationResponse, type NarrativeResponse, type Account, type CheckRequest, type CheckResponse, type OrderRequest, type OrderResponse } from "./types";

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    readonly details?: Record<string, unknown> | null,
    /** Секунды из заголовка Retry-After: 429 каталога говорит, когда пробовать снова. */
    readonly retryAfter?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// Версия в пути: внешний клиент закрепляется за /v1, прежние адреса остаются устаревшими.
const API_PREFIX = "/v1";

// Сессия живёт столько же, сколько вкладка: по ней сервер собирает шаги одного разбора.
const SESSION_KEY = "pretrade-session-id";

/** Отмена запроса: живая проверка по вводу отменяет предыдущий расчёт, чтобы ответ не догнал новый. */
export interface RequestOptions {
  signal?: AbortSignal;
}

function sessionId(): string {
  const existing = window.sessionStorage.getItem(SESSION_KEY);
  if (existing) {
    return existing;
  }
  const created = typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `s-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  window.sessionStorage.setItem(SESSION_KEY, created);
  return created;
}

async function request<T>(path: string, init: RequestInit, options: RequestOptions = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_PREFIX}${path}`, {
      ...init,
      signal: options.signal,
      headers: {
        "Content-Type": "application/json",
        "X-Session-Id": sessionId(),
        ...(init.headers ?? {}),
      },
    });
  } catch (error) {
    // Отмена — не сбой: экран не должен показывать ошибку из-за того, что клиент продолжил ввод.
    if (options.signal?.aborted || (error instanceof DOMException && error.name === "AbortError")) {
      throw new ApiError("ABORTED", "Запрос отменён.", 0);
    }
    throw new ApiError("NETWORK", "Сервер проверки недоступен.", 0);
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const envelope = (payload as { error?: { code?: string; message?: string; details?: Record<string, unknown> } } | null)?.error;
    const retryAfterRaw = Number(response.headers.get("Retry-After"));
    throw new ApiError(
      envelope?.code ?? "INTERNAL",
      envelope?.message ?? `Сервер ответил ${response.status}.`,
      response.status,
      envelope?.details ?? null,
      Number.isFinite(retryAfterRaw) && retryAfterRaw > 0 ? Math.ceil(retryAfterRaw) : undefined,
    );
  }
  return payload as T;
}

export function postCheck(body: CheckRequest, options: RequestOptions = {}): Promise<CheckResponse> {
  return request<CheckResponse>("/check", { method: "POST", body: JSON.stringify(body) }, options);
}

export function fetchInvestigation(body: CheckRequest, options: RequestOptions = {}): Promise<InvestigationResponse> {
  return request<InvestigationResponse>(
    "/check/investigate",
    { method: "POST", body: JSON.stringify(body) },
    options,
  );
}

export function fetchNarrative(body: CheckRequest, options: RequestOptions = {}): Promise<NarrativeResponse> {
  return request<NarrativeResponse>(
    "/check/narrative",
    { method: "POST", body: JSON.stringify(body) },
    options,
  );
}

/** Параметры поиска бумаги: пустой запрос означает «показать избранное клиента». */
export interface InstrumentQuery {
  query?: string;
  kinds?: InstrumentKind[];
  limit?: number;
}

/**
 * Поиск бумаг в каталоге. Пустой `query` возвращает избранное клиента — им экран открывается
 * до ввода (ADR-0030). Ошибка исчерпанного бюджета приходит кодом `INSTRUMENTS_BUDGET_EXHAUSTED`.
 */
export function listInstruments(
  params: InstrumentQuery = {},
  options: RequestOptions = {},
): Promise<InstrumentsResponse> {
  const search = new URLSearchParams();
  const query = params.query?.trim();
  if (query) {
    search.set("query", query);
  }
  for (const kind of params.kinds ?? []) {
    search.append("kinds", kind);
  }
  if (params.limit) {
    search.set("limit", String(params.limit));
  }
  const suffix = search.toString() ? `?${search}` : "";
  return request<InstrumentsResponse>(`/instruments${suffix}`, { method: "GET" }, options);
}

/** Карточка инструмента: лотность и шаг цены нужны экрану до первой проверки. */
export function fetchInstrument(
  instrumentUid: string,
  options: RequestOptions = {},
): Promise<InstrumentCardResponse> {
  return request<InstrumentCardResponse>(
    `/instruments/${encodeURIComponent(instrumentUid)}`,
    { method: "GET" },
    options,
  );
}

export function postOrder(body: OrderRequest): Promise<OrderResponse> {
  return request<OrderResponse>("/orders", { method: "POST", body: JSON.stringify(body) });
}

export interface JournalEvent {
  step: "check" | "alternative_applied" | "order_sent" | "status_seen";
  action: string;
  before?: Record<string, string | number | boolean | null>;
  after?: Record<string, string | number | boolean | null>;
  eventId?: string;
}

export interface JournalEventResult {
  recorded: boolean;
  sessionId: string;
  seq?: number | null;
  reason?: string | null;
}

export function postJournalEvent(event: JournalEvent): Promise<JournalEventResult> {
  return request<JournalEventResult>("/journal/events", {
    method: "POST",
    body: JSON.stringify(event),
  });
}

export function listAccounts(): Promise<Account[]> {
  return request<Account[]>("/accounts", { method: "GET" });
}
