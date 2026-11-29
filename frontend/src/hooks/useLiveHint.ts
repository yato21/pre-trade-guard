import { useCallback, useEffect, useRef, useState } from "react";

import { type RequestOptions, postCheck } from "@/api/client";
import { type CheckRequest, type CheckResponse } from "@/api/types";
import { type HintState, hintFromCheck, hintFromError, isAborted } from "@/domain/hint";

export interface LiveHintApi {
  postCheck: (body: CheckRequest, options?: RequestOptions) => Promise<CheckResponse>;
}

export interface LiveHintOptions {
  api?: LiveHintApi;
  /** Пауза после последнего ввода: клиент печатает, а мы не считаем на каждую цифру. */
  delayMs?: number;
  /** Не чаще одного запроса в этот интервал: считаем по свежему стакану, но не забиваем сервер. */
  minIntervalMs?: number;
}

export interface LiveHintResult {
  hint: HintState;
  /** Последний полученный ответ: из него лист берёт детали. */
  check: CheckResponse | null;
  /** Запрос, который дал этот ответ: с ним связаны текст и расследование. */
  checkRequest: CheckRequest | null;
  /** Ручной повтор без дебаунса — для кнопки «Повторить проверку». */
  refresh: () => void;
}

const DEFAULT_API: LiveHintApi = { postCheck };

export const HINT_DELAY_MS = 400;
export const HINT_MIN_INTERVAL_MS = 2000;

/**
 * Живая подсказка по вводу: дебаунс 400 мс, не чаще одного запроса в 2 секунды,
 * предыдущий запрос отменяется. Ошибка отмены не показывается — иначе строка
 * мигала бы ошибкой каждый раз, когда клиент продолжает печатать.
 */
export function useLiveHint(
  request: CheckRequest | null,
  options: LiveHintOptions = {},
): LiveHintResult {
  const {
    api = DEFAULT_API,
    delayMs = HINT_DELAY_MS,
    minIntervalMs = HINT_MIN_INTERVAL_MS,
  } = options;

  const [hint, setHint] = useState<HintState>({ kind: "idle" });
  const [check, setCheck] = useState<CheckResponse | null>(null);
  const [checkRequest, setCheckRequest] = useState<CheckRequest | null>(null);

  const requestRef = useRef(request);
  requestRef.current = request;

  const lastStartRef = useRef(0);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const keyRef = useRef<string | null>(null);

  const key = request ? JSON.stringify(request) : null;

  const run = useCallback(
    (body: CheckRequest, currentKey: string) => {
      const start = () => {
        const wait = minIntervalMs - (Date.now() - lastStartRef.current);
        if (wait > 0) {
          timerRef.current = setTimeout(start, wait);
          return;
        }
        lastStartRef.current = Date.now();
        controllerRef.current?.abort();
        const own = new AbortController();
        controllerRef.current = own;
        api.postCheck(body, { signal: own.signal }).then(
          (result) => {
            if (keyRef.current !== currentKey) {
              return;
            }
            setCheck(result);
            setCheckRequest(body);
            setHint(hintFromCheck(result));
          },
          (error: unknown) => {
            if (keyRef.current !== currentKey || isAborted(error)) {
              return;
            }
            setHint(hintFromError(error));
          },
        );
      };
      start();
    },
    [api, minIntervalMs],
  );

  useEffect(() => {
    keyRef.current = key;
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    controllerRef.current?.abort();

    if (!request || !key) {
      setHint({ kind: "idle" });
      setCheck(null);
      setCheckRequest(null);
      return;
    }

    setHint({ kind: "checking" });

    timerRef.current = setTimeout(() => run(request, key), delayMs);
    return () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [key, delayMs, run]); // request читается через замыкание ключа: пересчёт только по нему

  // Размонтирование не оставляет ни таймера, ни запроса: ответ некому адресовать.
  useEffect(
    () => () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      controllerRef.current?.abort();
    },
    [],
  );

  const refresh = useCallback(() => {
    const body = requestRef.current;
    const currentKey = keyRef.current;
    if (!body || !currentKey) {
      return;
    }
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    setHint({ kind: "checking" });
    run(body, currentKey);
  }, [run]);

  return { hint, check, checkRequest, refresh };
}
