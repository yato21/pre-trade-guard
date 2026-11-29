import { useCallback, useEffect, useRef, useState } from "react";

import { type JournalEvent, ApiError, fetchInvestigation, fetchNarrative, listAccounts, postCheck, postOrder, postJournalEvent } from "@/api/client";
import { type Account, type CheckRequest, type CheckResponse, type InvestigationResponse, type NarrativeResponse, type OrderRequest, type OrderResponse } from "@/api/types";
import { accountLabel } from "@/domain/account";
import { type OrderFormValue, DEFAULT_FORM, buildCheckRequest, validateForm } from "@/domain/order";

export type FlowStatus = "idle" | "checking" | "checked" | "sending" | "sent" | "error";

export interface FlowError {
  code: string;
  message: string;
}

export interface CheckApi {
  listAccounts: () => Promise<Account[]>;
  postCheck: (body: CheckRequest) => Promise<CheckResponse>;
  fetchNarrative: (body: CheckRequest) => Promise<NarrativeResponse>;
  fetchInvestigation: (body: CheckRequest) => Promise<InvestigationResponse>;
  postOrder: (body: OrderRequest) => Promise<OrderResponse>;
}

export interface UseCheckFlowResult {
  form: OrderFormValue;
  accounts: Account[];
  accountsError: string | null;
  fieldErrors: Partial<Record<keyof OrderFormValue, string>>;
  status: FlowStatus;
  check: CheckResponse | null;
  narrative: NarrativeResponse | null;
  narrativeLoading: boolean;
  investigation: InvestigationResponse | null;
  investigationLoading: boolean;
  /** Сбой записи в журнал действий: видно, но сценарий не ломает. */
  journalError: string | null;
  order: OrderResponse | null;
  error: FlowError | null;
  setField: (patch: Partial<OrderFormValue>) => void;
  /** Принять результат живой проверки: числа уже пришли, текст — по требованию. */
  adopt: (check: CheckResponse, request: CheckRequest) => void;
  /**
   * Забыть текущий ответ проверки: смена бумаги не оставляет ни чисел, ни текста
   * прежней. Ответ в полёте тоже отбрасывается — иначе он «доживёт» до новой бумаги.
   */
  reset: () => void;
  /** Загрузить текст и расследование для последнего ответа (лист открыт). */
  loadDetails: () => void;
  runCheck: () => Promise<void>;
  send: () => Promise<void>;
  applyAlternative: (price: string) => Promise<void>;
  retry: () => Promise<void>;
}

function newKey(): string {
  const generator = globalThis.crypto?.randomUUID;
  return generator ? generator.call(globalThis.crypto) : `key-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function toFlowError(failure: unknown, fallback: string): FlowError {
  const apiError = failure instanceof ApiError ? failure : new ApiError("INTERNAL", fallback, 0);
  return { code: apiError.code, message: apiError.message };
}

export function useCheckFlow(
  api: Partial<CheckApi> = {},
  initialForm: OrderFormValue = DEFAULT_FORM,
): UseCheckFlowResult {
  const client = useRef<CheckApi>({
    listAccounts,
    postCheck,
    fetchNarrative,
    fetchInvestigation,
    postOrder,
    ...api,
  }).current;
  const [form, setForm] = useState<OrderFormValue>(initialForm);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [accountsError, setAccountsError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<keyof OrderFormValue, string>>>({});
  const [status, setStatus] = useState<FlowStatus>("idle");
  const [check, setCheck] = useState<CheckResponse | null>(null);
  // Текст приходит отдельным запросом: числа показываются сразу, текст доезжает следом.
  const [narrative, setNarrative] = useState<NarrativeResponse | null>(null);
  const [narrativeLoading, setNarrativeLoading] = useState(false);
  // Расследование запускается только при аномалии: спокойная заявка не тратит вызовы.
  const [investigation, setInvestigation] = useState<InvestigationResponse | null>(null);
  // Запись в журнал — вспомогательная: её сбой виден, но сценарий не ломает.
  const [journalError, setJournalError] = useState<string | null>(null);
  const [investigationLoading, setInvestigationLoading] = useState(false);
  const [order, setOrder] = useState<OrderResponse | null>(null);
  const [error, setError] = useState<FlowError | null>(null);

  const formRef = useRef(form);
  const checkRef = useRef(check);
  const checkTokenRef = useRef(0);
  const sendKeyRef = useRef<string | null>(null);
  const failedActionRef = useRef<"check" | "send" | null>(null);
  const lastRequestRef = useRef<CheckRequest | null>(null);
  // Какой ответ уже получил текст: лист открывается много раз, запрос уходит один.
  const detailsTokenRef = useRef<number | null>(null);

  checkRef.current = check;

  useEffect(() => {
    let cancelled = false;
    client
      .listAccounts()
      .then((items) => {
        if (cancelled) {
          return;
        }
        const labeled = items.map((item) => ({ ...item, name: accountLabel(item) }));
        setAccounts(labeled);
        setForm((previous) => {
          const next = { ...previous, accountId: previous.accountId || labeled[0]?.id || "" };
          formRef.current = next;
          return next;
        });
      })
      .catch(() => {
        if (!cancelled) {
          setAccountsError("Счета не загрузились. Проверка недоступна.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [client]);

  const setField = useCallback((patch: Partial<OrderFormValue>) => {
    checkTokenRef.current += 1;
    sendKeyRef.current = null;
    failedActionRef.current = null;
    setForm((previous) => {
      // Класс бумаги приходит вместе с тикером из карточки: правка формы его не выводит.
      const next = { ...previous, ...patch };
      formRef.current = next;
      return next;
    });
    setFieldErrors((previous) => {
      const next = { ...previous };
      for (const key of Object.keys(patch) as (keyof OrderFormValue)[]) {
        delete next[key];
      }
      return next;
    });
    // Правка формы отменяет право отправки: до нового ответа заявка не «checked».
    setStatus((previous) => (previous === "sending" ? previous : "idle"));
    setOrder(null);
    setError(null);
  }, []);

  /**
   * Текст модели и расследование — отдельные запросы. Живой пересчёт их не
   * запускает: они уходят, когда клиент открыл лист, а не на каждую цифру.
   */
  const startDetails = useCallback(
    (result: CheckResponse, request: CheckRequest, token: number) => {
      setNarrative(null);
      setNarrativeLoading(true);
      void client
        .fetchNarrative(request)
        .then((text) => {
          if (token === checkTokenRef.current) {
            setNarrative(text);
          }
        })
        .catch(() => {
          if (token === checkTokenRef.current) {
            setNarrative(null);
          }
        })
        .finally(() => {
          if (token === checkTokenRef.current) {
            setNarrativeLoading(false);
          }
        });

      setInvestigation(null);
      setInvestigationLoading(false);
      if (result.anomalies.length === 0) {
        return;
      }
      setInvestigationLoading(true);
      void client
        .fetchInvestigation(request)
        .then((answer) => {
          if (token === checkTokenRef.current) {
            setInvestigation(answer);
          }
        })
        .catch(() => {
          if (token === checkTokenRef.current) {
            // Отказ виден в карточке как незавершённое расследование, а не пропадает.
            setInvestigation({
              contractVersion: 1,
              requestId: "",
              anomalies: [],
              facts: [],
              text: "",
              degraded: true,
              reason: "network",
              sources: [],
            });
          }
        })
        .finally(() => {
          if (token === checkTokenRef.current) {
            setInvestigationLoading(false);
          }
        });
    },
    [client],
  );

  const adopt = useCallback((result: CheckResponse, request: CheckRequest) => {
    ++checkTokenRef.current;
    failedActionRef.current = null;
    sendKeyRef.current = newKey();
    lastRequestRef.current = request;
    detailsTokenRef.current = null;
    setCheck(result);
    setStatus((previous) =>
      previous === "sending" || previous === "sent" ? previous : "checked",
    );
    setError(null);
    setNarrative(null);
    setNarrativeLoading(false);
    setInvestigation(null);
    setInvestigationLoading(false);
  }, []);

  /**
   * Сброс текущего ответа. Вызывается при смене бумаги: иначе ответ прежней бумаги
   * продолжает питать лист числами и текстом, пока не придёт новый (C-024, B1).
   * Сброс инвалидирует ответ в полёте и забывает запрос, с которым связан текст.
   * Идущую отправку он не трогает: заявка уже ушла, менять её состояние нельзя.
   */
  const reset = useCallback(() => {
    checkTokenRef.current += 1;
    checkRef.current = null;
    lastRequestRef.current = null;
    detailsTokenRef.current = null;
    failedActionRef.current = null;
    sendKeyRef.current = null;
    setCheck(null);
    setNarrative(null);
    setNarrativeLoading(false);
    setInvestigation(null);
    setInvestigationLoading(false);
    setError(null);
    // Статус «sending»/«sent» — про уже отправленную заявку, а не про ответ проверки.
    setStatus((previous) => (previous === "sending" || previous === "sent" ? previous : "idle"));
  }, []);

  const loadDetails = useCallback(() => {
    const request = lastRequestRef.current;
    const current = checkRef.current;
    if (!request || !current) {
      return;
    }
    if (detailsTokenRef.current === checkTokenRef.current) {
      return;
    }
    detailsTokenRef.current = checkTokenRef.current;
    startDetails(current, request, checkTokenRef.current);
  }, [startDetails]);

  const runCheck = useCallback(
    async (source?: OrderFormValue) => {
      const current = source ?? formRef.current;
      const errors = validateForm(current);
      setFieldErrors(errors);
      if (Object.keys(errors).length > 0) {
        return;
      }
      const token = ++checkTokenRef.current;
      failedActionRef.current = null;
      setStatus("checking");
      setError(null);
      setNarrative(null);
      setNarrativeLoading(false);
      setInvestigation(null);
      setInvestigationLoading(false);
      try {
        const result = await client.postCheck(buildCheckRequest(current));
        // Ответ старого запроса не должен переводить изменённую форму в checked.
        if (token !== checkTokenRef.current) {
          return;
        }
        sendKeyRef.current = newKey();
        setCheck(result);
        setStatus("checked");
        lastRequestRef.current = buildCheckRequest(current);
        detailsTokenRef.current = token;
        startDetails(result, lastRequestRef.current, token);
      } catch (failure) {
        if (token !== checkTokenRef.current) {
          return;
        }
        // C-020: неудачная проверка не оставляет числа прошлой заявки на экране.
        setCheck(null);
        failedActionRef.current = "check";
        setError(toFlowError(failure, "Проверка не удалась."));
        setStatus("error");
      }
    },
    [client],
  );

  const performSend = useCallback(async () => {
    const currentCheck = checkRef.current;
    if (currentCheck === null) {
      return;
    }
    const current = formRef.current;
    const idempotencyKey = (sendKeyRef.current ??= newKey());
    setStatus("sending");
    setError(null);
    try {
      const result = await client.postOrder({ ...buildCheckRequest(current), idempotencyKey });
      sendKeyRef.current = null;
      failedActionRef.current = null;
      setOrder(result);
      // Шаг «статус увиден» отмечает интерфейс: сервер о просмотре не знает.
      sendJournalEvent({
        step: "status_seen",
        action: "статус заявки просмотрен",
        before: { orderId: result.orderId },
        after: { status: result.status },
      }).catch(() => undefined);
      setStatus("sent");
    } catch (failure) {
      failedActionRef.current = "send";
      setError(toFlowError(failure, "Отправка не удалась."));
      setStatus("error");
    }
  }, [client]);

  const send = useCallback(async () => {
    if (status !== "checked" || checkRef.current === null) {
      return;
    }
    await performSend();
  }, [performSend, status]);

  const applyAlternative = useCallback(
    async (price: string) => {
      if (status === "checking" || status === "sending") {
        return;
      }
      const previous = formRef.current;
      const next = { ...previous, orderType: "limit" as const, price };
      formRef.current = next;
      // Выбор альтернативы знает только интерфейс: отправляем событие, не мешая сценарию.
      sendJournalEvent({
        step: "alternative_applied",
        action: "применена альтернатива",
        before: { price: previous.price, quantity: previous.quantity },
        after: { price, quantity: previous.quantity },
      }).catch(() => undefined);
      setForm(next);
      checkTokenRef.current += 1;
      sendKeyRef.current = null;
      failedActionRef.current = null;
      // Новая цена — новая проверка: до её ответа отправлять нечего.
      setStatus("idle");
      await runCheck(next);
    },
    [runCheck, status],
  );

  // Отправка события журнала: ошибку показываем, но сценарий не останавливаем.
  const sendJournalEvent = useCallback(async (event: JournalEvent) => {
    try {
      const result = await postJournalEvent(event);
      setJournalError(result.recorded ? null : "Событие в журнал не записано.");
    } catch {
      setJournalError("Журнал действий недоступен: шаг не записан.");
    }
  }, []);

  const retry = useCallback(async () => {
    if (status !== "error") {
      return;
    }
    if (failedActionRef.current === "send" && checkRef.current !== null) {
      await performSend();
      return;
    }
    await runCheck();
  }, [performSend, runCheck, status]);

  return {
    form,
    accounts,
    accountsError,
    fieldErrors,
    status,
    check,
    narrative,
    narrativeLoading,
    investigation,
    journalError,
    investigationLoading,
    order,
    error,
    setField,
    adopt,
    reset,
    loadDetails,
    runCheck,
    send,
    applyAlternative,
    retry,
  };
}
