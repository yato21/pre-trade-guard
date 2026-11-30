import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, type JournalEvent, type RequestOptions, fetchInvestigation, fetchNarrative, listAccounts, postCheck, postOrder, postJournalEvent, streamInvestigation, streamNarrative } from "@/api/client";
import { type Account, type CheckRequest, type CheckResponse, type InvestigationResponse, type NarrativeResponse, type OrderRequest, type OrderResponse } from "@/api/types";
import { accountLabel } from "@/domain/account";
import { type OrderFormValue, DEFAULT_FORM, buildCheckRequest, validateForm } from "@/domain/order";
import { newId } from "@/lib/ids";

type FlowStatus = "idle" | "checking" | "checked" | "sending" | "sent" | "error";

export interface CheckApi {
  listAccounts: () => Promise<Account[]>;
  postCheck: (body: CheckRequest) => Promise<CheckResponse>;
  fetchNarrative: (body: CheckRequest, options?: RequestOptions) => Promise<NarrativeResponse>;
  streamNarrative?: (
    body: CheckRequest,
    handlers: { onDelta?: (text: string) => void; signal?: AbortSignal; checkId?: string },
  ) => Promise<NarrativeResponse>;
  fetchInvestigation: (body: CheckRequest, options?: RequestOptions) => Promise<InvestigationResponse>;
  streamInvestigation?: (
    body: CheckRequest,
    handlers: { onDelta?: (text: string) => void; signal?: AbortSignal; checkId?: string },
  ) => Promise<InvestigationResponse>;
  postOrder: (body: OrderRequest) => Promise<OrderResponse>;
}

interface UseCheckFlowResult {
  form: OrderFormValue;
  accounts: Account[];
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
}

export function useCheckFlow(
  api: Partial<CheckApi> = {},
  initialForm: OrderFormValue = DEFAULT_FORM,
): UseCheckFlowResult {
  const client = useRef<CheckApi>({
    listAccounts,
    postCheck,
    fetchNarrative,
    streamNarrative,
    fetchInvestigation,
    streamInvestigation,
    postOrder,
    ...api,
  }).current;
  const [form, setForm] = useState<OrderFormValue>(initialForm);
  const [accounts, setAccounts] = useState<Account[]>([]);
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

  const formRef = useRef(form);
  const checkRef = useRef(check);
  const checkTokenRef = useRef(0);
  const sendKeyRef = useRef<string | null>(null);
  // Отправка идёт или уже принята: поздний ответ проверки не вправе перетирать статус и ключ
  // идемпотентности, иначе повтор после сбоя уходит с новым ключом (вторая заявка), а кнопка
  // снова становится активной во время полёта (двойная отправка). Ревью PR #58.
  const orderInFlightRef = useRef(false);
  const orderSentRef = useRef(false);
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
      .catch(() => undefined);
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
  }, []);

  /**
   * Текст модели и расследование — отдельные запросы. Живой пересчёт их не
   * запускает: они уходят, когда клиент открыл лист, а не на каждую цифру.
   */
  const startDetails = useCallback(
    (result: CheckResponse, request: CheckRequest, token: number) => {
      setNarrative(null);
      setNarrativeLoading(true);
      // Текст и расследование склеиваются с расчётом одним идентификатором проверки: иначе
      // три запроса одного действия в серверном логе неразличимы (C-031).
      const options: RequestOptions = { checkId: result.requestId };
      // Сначала поток: текст появляется по мере генерации. Если поток недоступен или
      // оборвался, экран уходит на обычный JSON-путь — поведение карточки не меняется.
      let accumulated = "";
      const partial = (piece: string): void => {
        if (token !== checkTokenRef.current) {
          return;
        }
        // Дельты — куски текста, а не готовые абзацы: их нужно складывать, иначе каждое
        // слово заменяет предыдущее и текст виден только целиком в конце.
        accumulated += piece;
        setNarrative({
          contractVersion: 1,
          requestId: result.requestId,
          text: accumulated,
          degraded: false,
          sources: [],
        });
      };
      const stream = client.streamNarrative
        ? client.streamNarrative(request, { onDelta: partial, checkId: result.requestId })
        : Promise.reject(new ApiError("STREAM_UNAVAILABLE", "Поток не поддерживается.", 0));
      void stream
        .then((answer) => {
          if (token === checkTokenRef.current) {
            // Финальный ответ авторитетен, но пустой текст не стирает уже показанное:
            // поток мог отдать дельты и оборваться.
            setNarrative(answer.text ? answer : { ...answer, text: accumulated });
          }
        })
        .catch((error: unknown) => {
          if (error instanceof ApiError && error.code === "ABORTED") {
            return;
          }
          return client
            .fetchNarrative(request, options)
            .then((text) => {
              if (token === checkTokenRef.current) {
                setNarrative(text);
              }
            })
            .catch(() => {
              if (token === checkTokenRef.current) {
                setNarrative(null);
              }
            });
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
      // Объяснение тоже приходит потоком: блок «что могло повлиять» наполняется по мере генерации.
      let investigationText = "";
      const investigationPartial = (piece: string): void => {
        if (token !== checkTokenRef.current) {
          return;
        }
        investigationText += piece;
        setInvestigation({
          contractVersion: 1,
          requestId: result.requestId,
          anomalies: result.anomalies,
          facts: [],
          text: investigationText,
          degraded: false,
          sources: [],
        });
      };
      const investigationStream = client.streamInvestigation
        ? client.streamInvestigation(request, {
            onDelta: investigationPartial,
            checkId: result.requestId,
          })
        : Promise.reject(new ApiError("STREAM_UNAVAILABLE", "Поток не поддерживается.", 0));
      void investigationStream
        .then((answer) => {
          if (token === checkTokenRef.current) {
            setInvestigation(answer.text ? answer : { ...answer, text: investigationText });
          }
        })
        .catch((error: unknown) => {
          if (error instanceof ApiError && error.code === "ABORTED") {
            return;
          }
          return client
            .fetchInvestigation(request, options)
            .then((answer) => {
              if (token === checkTokenRef.current) {
                setInvestigation(answer);
              }
            })
            .catch(() => {
              if (token === checkTokenRef.current) {
                // Отказ виден в карточке: показываем, что расследование не удалось.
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
            });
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
    // Тот же запрос (живая проверка догнала явную) не сбрасывает уже запрошенный текст:
    // иначе лист открыт, а карточка платит за второй вызов модели теми же числами.
    const sameRequest = lastRequestRef.current !== null
      && JSON.stringify(lastRequestRef.current) === JSON.stringify(request);
    failedActionRef.current = null;
    sendKeyRef.current = newId();
    lastRequestRef.current = request;
    setCheck(result);
    setStatus((previous) =>
      previous === "sending" || previous === "sent" ? previous : "checked",
    );
    if (sameRequest) {
      return;
    }
    ++checkTokenRef.current;
    detailsTokenRef.current = null;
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
      // Отправка идёт или заявка уже принята: расчёт обновляет карточку, но не статус
      // отправки — иначе кнопка снова активна и второй клик создаёт вторую заявку (ревью #58).
      if (!orderInFlightRef.current && !orderSentRef.current) {
        setStatus("checking");
      }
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
        setCheck(result);
        if (!orderInFlightRef.current && !orderSentRef.current) {
          sendKeyRef.current = newId();
          setStatus("checked");
        }
        lastRequestRef.current = buildCheckRequest(current);
        detailsTokenRef.current = token;
        startDetails(result, lastRequestRef.current, token);
      } catch (failure) {
        if (token !== checkTokenRef.current) {
          return;
        }
        // C-020: неудачная проверка не оставляет числа прошлой заявки на экране.
        setCheck(null);
        if (!orderInFlightRef.current && !orderSentRef.current) {
          failedActionRef.current = "check";
          setStatus("error");
        }
      }
    },
    [client],
  );

  const performSend = useCallback(async () => {
    const current = formRef.current;
    const idempotencyKey = (sendKeyRef.current ??= newId());
    orderInFlightRef.current = true;
    setStatus("sending");
    try {
      const result = await client.postOrder({ ...buildCheckRequest(current), idempotencyKey });
      orderSentRef.current = true;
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
      setStatus("error");
    } finally {
      // Ключ сохраняется при сбое: повтор уходит с тем же ключом идемпотентности.
      orderInFlightRef.current = false;
    }
  }, [client]);

  /**
   * Отправка из «checked» и повтор упавшей отправки: ключ идемпотентности уже
   * лежит в `sendKeyRef`, поэтому вторая попытка не создаёт вторую заявку.
   * Проверку повторяет экран через `live.refresh`, а не этот хук.
   */
  const send = useCallback(async () => {
    // Статус может быть перетёрт поздним ответом проверки, поэтому сверяемся и со ссылками.
    if (status === "sending" || status === "sent" || orderInFlightRef.current || orderSentRef.current) {
      return;
    }
    // Повтор после сбоя отправки сохраняет ключ идемпотентности: новый расчёт его сбросил бы,
    // и брокер получил бы вторую заявку. Здесь только повтор.
    if (status === "error" && failedActionRef.current === "send") {
      await performSend();
      return;
    }
    // Проверка не блокирует основной сценарий: если свежего результата нет или он устарел,
    // считаем и сразу отправляем. Заявку всё равно перепроверяет сервер, а пользователь
    // официального клиента не должен ждать нас, чтобы нажать «Купить».
    // Проверка — параллельное справочное действие (как новости или показатели бумаги): она
    // не задерживает и не блокирует заявку. Отправляем сразу, а расчёт запускаем рядом.
    if (status !== "checked" || checkRef.current === null) {
      void runCheck();
    }
    await performSend();
  }, [performSend, runCheck, status]);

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
      // Вторую проверку не запускаем: форма изменилась, и живую подсказку посчитает
      // useLiveHint, а её результат придёт в карточку через adopt. Раньше на одно
      // действие уходило три расчёта (замер e2e 30.11).
    },
    [status],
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

  return {
    form,
    accounts,
    fieldErrors,
    status,
    check,
    narrative,
    narrativeLoading,
    investigation,
    journalError,
    investigationLoading,
    order,
    setField,
    adopt,
    reset,
    loadDetails,
    runCheck,
    send,
    applyAlternative,
  };
}
