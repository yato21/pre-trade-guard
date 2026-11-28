import type {
  InvestigationResponse,
  NarrativeResponse, Account, CheckRequest, CheckResponse, OrderRequest, OrderResponse } from "./types";

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    readonly details?: Record<string, unknown> | null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// Версия в пути: внешний клиент закрепляется за /v1, прежние адреса остаются устаревшими.
const API_PREFIX = "/v1";

// Сессия живёт столько же, сколько вкладка: по ней сервер собирает шаги одного разбора.
const SESSION_KEY = "pretrade-session-id";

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

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_PREFIX}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        "X-Session-Id": sessionId(),
        ...(init.headers ?? {}),
      },
    });
  } catch (error) {
    throw new ApiError("NETWORK", "Сервер проверки недоступен.", 0);
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const envelope = (payload as { error?: { code?: string; message?: string; details?: Record<string, unknown> } } | null)?.error;
    throw new ApiError(
      envelope?.code ?? "INTERNAL",
      envelope?.message ?? `Сервер ответил ${response.status}.`,
      response.status,
      envelope?.details ?? null,
    );
  }
  return payload as T;
}

export function postCheck(body: CheckRequest): Promise<CheckResponse> {
  return request<CheckResponse>("/check", { method: "POST", body: JSON.stringify(body) });
}

export function fetchInvestigation(body: CheckRequest): Promise<InvestigationResponse> {
  return request<InvestigationResponse>("/check/investigate", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function fetchNarrative(body: CheckRequest): Promise<NarrativeResponse> {
  return request<NarrativeResponse>("/check/narrative", {
    method: "POST",
    body: JSON.stringify(body),
  });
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
