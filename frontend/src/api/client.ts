import { newId } from "@/lib/ids";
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
  /**
   * Идентификатор проверки, к которой относится запрос. Текст карточки и расследование
   * уходят отдельными запросами и без него не склеиваются с расчётом в серверном логе (C-031).
   */
  checkId?: string;
}

function sessionId(): string {
  const existing = window.sessionStorage.getItem(SESSION_KEY);
  if (existing) {
    return existing;
  }
  const created = newId();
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
        // Сквозная корреляция: сервер вернёт этот же id заголовком и запишет его в лог.
        "X-Request-Id": newId(),
        ...(options.checkId ? { "X-Check-Id": options.checkId } : {}),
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

export interface NarrativeStreamHandlers {
  onDelta?: (text: string) => void;
  signal?: AbortSignal;
  /** Идентификатор проверки: по нему поток склеивается с расчётом в серверном логе. */
  checkId?: string;
}

/** Разобрать одно SSE-событие: `event: имя` и `data: JSON`. */
function parseSse(raw: string): { name: string; data: unknown } | null {
  let name = "message";
  let data = "";
  for (const line of raw.split("\n")) {
    if (line.startsWith("event:")) {
      name = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      data += line.slice("data:".length).trim();
    }
  }
  if (!data) {
    return null;
  }
  try {
    return { name, data: JSON.parse(data) };
  } catch {
    return null;
  }
}

/**
 * Текст карточки потоком: дельты приходят по мере генерации, финальный ответ — в `done`.
 *
 * Существующий `fetchNarrative` остаётся: экран использует его как запасной путь, если
 * поток недоступен. Ошибка в потоке приходит событием `error` в конверте контракта.
 */
/** Открыть SSE-поток: те же заголовки корреляции, что у обычных запросов. */
async function openStream(
  path: string,
  body: CheckRequest,
  handlers: NarrativeStreamHandlers,
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${API_PREFIX}${path}`, {
      method: "POST",
      body: JSON.stringify(body),
      signal: handlers.signal,
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        "X-Session-Id": sessionId(),
        "X-Request-Id": newId(),
        ...(handlers.checkId ? { "X-Check-Id": handlers.checkId } : {}),
      },
    });
  } catch (error) {
    if (handlers.signal?.aborted || (error instanceof DOMException && error.name === "AbortError")) {
      throw new ApiError("ABORTED", "Запрос отменён.", 0);
    }
    throw new ApiError("NETWORK", "Сервер проверки недоступен.", 0);
  }
  if (!response.ok || !response.body) {
    // Потока нет: вызывающий уйдёт на обычный JSON-путь.
    throw new ApiError("STREAM_UNAVAILABLE", `Сервер ответил ${response.status}.`, response.status);
  }
  return response;
}

/** Прочитать SSE-поток: дельты отдаются получателю, `done` возвращается вызывающему. */
async function readSse<T>(
  response: Response,
  handlers: NarrativeStreamHandlers,
  fallbackMessage: string,
): Promise<T> {
  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let done: T | null = null;
  let failure: ApiError | null = null;
  try {
    for (;;) {
      const chunk = await reader.read();
      if (chunk.value) {
        buffer += decoder.decode(chunk.value, { stream: true });
      }
      let index = buffer.indexOf("\n\n");
      while (index >= 0) {
        const event = parseSse(buffer.slice(0, index));
        buffer = buffer.slice(index + 2);
        if (event) {
          if (event.name === "delta") {
            handlers.onDelta?.(String((event.data as { text?: string }).text ?? ""));
          } else if (event.name === "done") {
            done = event.data as T;
          } else if (event.name === "error") {
            const envelope = (event.data as { code?: string; message?: string });
            failure = new ApiError(envelope.code ?? "INTERNAL", envelope.message ?? fallbackMessage, 0);
          }
        }
        index = buffer.indexOf("\n\n");
      }
      if (chunk.done) {
        break;
      }
    }
  } catch (error) {
    if (handlers.signal?.aborted || (error instanceof DOMException && error.name === "AbortError")) {
      throw new ApiError("ABORTED", "Запрос отменён.", 0);
    }
    throw new ApiError("NETWORK", "Поток оборвался.", 0);
  } finally {
    reader.releaseLock();
  }
  if (failure) {
    throw failure;
  }
  if (!done) {
    throw new ApiError("STREAM_ENDED", "Поток оборвался.", 0);
  }
  return done;
}

export async function streamNarrative(
  body: CheckRequest,
  handlers: NarrativeStreamHandlers = {},
): Promise<NarrativeResponse> {
  const response = await openStream("/check/narrative/stream", body, handlers);
  return readSse<NarrativeResponse>(response, handlers, "Текст карточки недоступен.");
}

/** Объяснение аномалий потоком: блок «что могло повлиять» наполняется по мере генерации. */
export async function streamInvestigation(
  body: CheckRequest,
  handlers: NarrativeStreamHandlers = {},
): Promise<InvestigationResponse> {
  const response = await openStream("/check/investigate/stream", body, handlers);
  return readSse<InvestigationResponse>(response, handlers, "Расследование недоступно.");
}

export function fetchNarrative(body: CheckRequest, options: RequestOptions = {}): Promise<NarrativeResponse> {
  return request<NarrativeResponse>(
    "/check/narrative",
    { method: "POST", body: JSON.stringify(body) },
    options,
  );
}

/** Параметры поиска бумаги: пустой запрос означает «показать избранное клиента». */
interface InstrumentQuery {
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

interface JournalEventResult {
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
