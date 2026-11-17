import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, listAccounts, postCheck, postOrder } from "../api/client";
import type { Account, CheckRequest, CheckResponse, OrderRequest, OrderResponse } from "../api/types";
import { accountLabel } from "../domain/account";
import { DEFAULT_FORM, buildCheckRequest, classCodeFor, validateForm, type OrderFormValue } from "../domain/order";

export type FlowStatus = "idle" | "checking" | "checked" | "stale" | "sending" | "sent" | "error";

export interface FlowError {
  code: string;
  message: string;
}

export interface CheckApi {
  listAccounts: () => Promise<Account[]>;
  postCheck: (body: CheckRequest) => Promise<CheckResponse>;
  postOrder: (body: OrderRequest) => Promise<OrderResponse>;
}

export interface UseCheckFlowResult {
  form: OrderFormValue;
  accounts: Account[];
  accountsError: string | null;
  fieldErrors: Partial<Record<keyof OrderFormValue, string>>;
  status: FlowStatus;
  check: CheckResponse | null;
  order: OrderResponse | null;
  error: FlowError | null;
  setField: (patch: Partial<OrderFormValue>) => void;
  runCheck: () => Promise<void>;
  send: () => Promise<void>;
  applyAlternative: (price: string) => Promise<void>;
  retry: () => Promise<void>;
}

function newKey(): string {
  const generator = globalThis.crypto?.randomUUID;
  return generator ? generator.call(globalThis.crypto) : `key-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function useCheckFlow(api: Partial<CheckApi> = {}): UseCheckFlowResult {
  const client = useRef<CheckApi>({ listAccounts, postCheck, postOrder, ...api }).current;
  const [form, setForm] = useState<OrderFormValue>(DEFAULT_FORM);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [accountsError, setAccountsError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<keyof OrderFormValue, string>>>({});
  const [status, setStatus] = useState<FlowStatus>("idle");
  const [check, setCheck] = useState<CheckResponse | null>(null);
  const [order, setOrder] = useState<OrderResponse | null>(null);
  const [error, setError] = useState<FlowError | null>(null);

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
        setForm((previous) => ({ ...previous, accountId: previous.accountId || labeled[0]?.id || "" }));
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
    setForm((previous) => {
      const next = { ...previous, ...patch };
      if (patch.ticker !== undefined) {
        const classCode = classCodeFor(patch.ticker);
        if (classCode) {
          next.classCode = classCode;
        }
      }
      return next;
    });
    setFieldErrors((previous) => {
      const next = { ...previous };
      for (const key of Object.keys(patch) as (keyof OrderFormValue)[]) {
        delete next[key];
      }
      return next;
    });
    setStatus((previous) => (previous === "checking" || previous === "sending" ? previous : previous === "idle" ? "idle" : "stale"));
    setOrder(null);
    setError(null);
  }, []);

  const runCheck = useCallback(
    async (source?: OrderFormValue) => {
      const current = source ?? form;
      const errors = validateForm(current);
      setFieldErrors(errors);
      if (Object.keys(errors).length > 0) {
        return;
      }
      setStatus("checking");
      setError(null);
      try {
        const result = await client.postCheck(buildCheckRequest(current));
        setCheck(result);
        setStatus("checked");
      } catch (failure) {
        const apiError = failure instanceof ApiError ? failure : new ApiError("INTERNAL", "Проверка не удалась.", 0);
        setError({ code: apiError.code, message: apiError.message });
        setStatus("error");
      }
    },
    [client, form],
  );

  const send = useCallback(async () => {
    if (status !== "checked" || check === null) {
      return;
    }
    setStatus("sending");
    setError(null);
    try {
      const result = await client.postOrder({ ...buildCheckRequest(form), idempotencyKey: newKey() });
      setOrder(result);
      setStatus("sent");
    } catch (failure) {
      const apiError = failure instanceof ApiError ? failure : new ApiError("INTERNAL", "Отправка не удалась.", 0);
      setError({ code: apiError.code, message: apiError.message });
      setStatus("error");
    }
  }, [check, client, form, status]);

  const applyAlternative = useCallback(
    async (price: string) => {
      const next = { ...form, orderType: "limit" as const, price };
      setForm(next);
      setStatus("stale");
      await runCheck(next);
    },
    [form, runCheck],
  );

  const retry = useCallback(async () => {
    if (status !== "error") {
      return;
    }
    if (check !== null) {
      setStatus("checked");
      await send();
      return;
    }
    await runCheck();
  }, [check, runCheck, send, status]);

  return {
    form,
    accounts,
    accountsError,
    fieldErrors,
    status,
    check,
    order,
    error,
    setField,
    runCheck,
    send,
    applyAlternative,
    retry,
  };
}
