import { type KeyboardEvent, type ReactElement, type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";

import { ApiError, fetchInstrument, listInstruments } from "@/api/client";
import { type InstrumentCard, type InstrumentSummary } from "@/api/types";
import { brandColors, logoText } from "@/lib/brand";
import {
  INSTRUMENT_KIND_LABELS,
  PICKER_EMPTY_HINT,
  PICKER_LIST_LABEL,
  PICKER_LOADING,
  PICKER_PLACEHOLDER,
  PICKER_QUAL_MARK,
  PICKER_QUERY_PLACEHOLDER,
  PICKER_RETRY,
  PICKER_SEARCH_LABEL,
  PICKER_TOO_OFTEN,
  PICKER_UNAVAILABLE,
  PICKER_WEEKEND_MARK,
  pickerFound,
  pickerTooOftenWait,
} from "@/lib/labels";
import { type InstrumentView } from "./instrument";

interface InstrumentPickerProps {
  /** Текущая бумага экрана: имя и тикер для подписи. Пустые строки — бумага не выбрана. */
  value: InstrumentView;
  /** Карточка выбранной бумаги: из неё экран берёт лот, класс и имя. */
  onSelect: (card: InstrumentCard) => void;
}

/** Пауза после последнего символа: каталог спрашиваем, когда клиент перестал печатать (C-024). */
export const PICKER_DEBOUNCE_MS = 350;
/** Минимум символов: одна буква — это ещё набор, а не запрос. */
export const PICKER_MIN_QUERY = 2;



/** Что показать вместо списка: текст причины и одно действие — повторить. */
interface Failure {
  message: string;
}

/**
 * Секунды до следующей попытки: заголовок `Retry-After` (`ApiError.retryAfter`), затем
 * `details` тела ошибки. Свободный текст для этого не разбирается: число из сообщения —
 * это догадка о формулировке сервера, а не данные (C-024).
 */
function retrySeconds(error: ApiError): number | null {
  if (typeof error.retryAfter === "number" && error.retryAfter > 0) {
    return error.retryAfter;
  }
  const details = error.details ?? {};
  const raw = details.retryAfter ?? details.retry_after;
  const parsed = Number(raw);
  if (Number.isFinite(parsed) && parsed > 0) {
    return Math.ceil(parsed);
  }
  return null;
}

/**
 * Ошибка каталога не должна выглядеть отказом проверки: у неё свой текст и своё
 * действие, а числа заявки на экране остаются нетронутыми.
 */
function failureFrom(error: unknown): Failure {
  if (error instanceof ApiError && (error.code === "INSTRUMENTS_BUDGET_EXHAUSTED" || error.status === 429)) {
    const seconds = retrySeconds(error);
    return {
      message: seconds === null ? PICKER_TOO_OFTEN : pickerTooOftenWait(seconds),
    };
  }
  return { message: PICKER_UNAVAILABLE };
}

/**
 * Выбор бумаги в шапке: клиент нажимает на бумагу, вводит тикер или название и
 * выбирает строку каталога. На пустой строке показывается избранное клиента, а
 * выбор применяется только после карточки: имя, класс и лот берутся из неё
 * (ADR-0030). Бумаги «только для квала» не скрываются — их видно с меткой, а
 * решение об отказе остаётся за гейтом проверки.
 */
export default function InstrumentPicker({ value, onSelect }: InstrumentPickerProps): ReactElement {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<InstrumentSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [active, setActive] = useState(0);
  const [pickingUid, setPickingUid] = useState<string | null>(null);
  const [pickFailure, setPickFailure] = useState<Failure | null>(null);

  const listId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listControllerRef = useRef<AbortController | null>(null);
  const cardControllerRef = useRef<AbortController | null>(null);

  const close = useCallback(() => {
    listControllerRef.current?.abort();
    listControllerRef.current = null;
    cardControllerRef.current?.abort();
    cardControllerRef.current = null;
    setOpen(false);
    setQuery("");
    setItems([]);
    setFailure(null);
    setPickFailure(null);
    setLoading(false);
    setPickingUid(null);
    // Фокус возвращается на кнопку-триггер: после закрытия списка клиент клавиатуры
    // не остаётся без точки опоры (как это делает лист — `Sheet.tsx`, `openerRef`).
    triggerRef.current?.focus();
  }, []);

  /** Пустой запрос — избранное клиента, непустой — поиск по каталогу. */
  const load = useCallback(async (term: string) => {
    listControllerRef.current?.abort();
    const controller = new AbortController();
    listControllerRef.current = controller;
    setLoading(true);
    setFailure(null);
    try {
      const response = term
        ? await listInstruments({ query: term }, { signal: controller.signal })
        : await listInstruments({}, { signal: controller.signal });
      if (controller.signal.aborted) {
        return;
      }
      setItems(response.items);
      setActive(0);
    } catch (error) {
      if (controller.signal.aborted || (error instanceof ApiError && error.code === "ABORTED")) {
        return;
      }
      setItems([]);
      setFailure(failureFrom(error));
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    }
  }, []);

  // Открытие: пустая строка — избранное клиента; если оно пусто, подсказываем набор.
  useEffect(() => {
    if (!open) {
      return;
    }
    const term = query.trim();
    if (term === "") {
      void load("");
      return;
    }
    if (term.length < PICKER_MIN_QUERY) {
      // Один символ: запрос не уходит, прошлый отменяется — подсказка вместо списка.
      listControllerRef.current?.abort();
      listControllerRef.current = null;
      setItems([]);
      setFailure(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    const timer = setTimeout(() => void load(term), PICKER_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [open, query, load]);

  useEffect(() => {
    if (open) {
      inputRef.current?.focus();
    }
  }, [open]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        close();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open, close]);

  // Размонтирование не оставляет ни списка, ни карточки: ответ некому адресовать.
  useEffect(
    () => () => {
      listControllerRef.current?.abort();
      cardControllerRef.current?.abort();
    },
    [],
  );

  const choose = useCallback(
    async (item: InstrumentSummary) => {
      cardControllerRef.current?.abort();
      const controller = new AbortController();
      cardControllerRef.current = controller;
      setPickingUid(item.instrumentUid);
      setPickFailure(null);
      try {
        const response = await fetchInstrument(item.instrumentUid, { signal: controller.signal });
        if (controller.signal.aborted) {
          return;
        }
        // До ответа карточки выбор не применяется: иначе экран покажет чужой лот и имя.
        onSelect(response.instrument);
        close();
      } catch (error) {
        if (controller.signal.aborted || (error instanceof ApiError && error.code === "ABORTED")) {
          return;
        }
        setPickFailure(failureFrom(error));
      } finally {
        if (!controller.signal.aborted) {
          setPickingUid(null);
        }
      }
    },
    [close, onSelect],
  );

  const retry = useCallback(() => {
    const term = query.trim();
    void load(term.length >= PICKER_MIN_QUERY ? term : "");
  }, [load, query]);

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>): void {
    if (event.key === "Escape") {
      close();
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (items.length === 0) {
        return;
      }
      setActive((previous) =>
        event.key === "ArrowDown" ? Math.min(previous + 1, items.length - 1) : Math.max(previous - 1, 0),
      );
      return;
    }
    if (event.key === "Enter") {
      // Enter выбирает строку списка и не отправляет заявку, пока список открыт.
      event.preventDefault();
      const item = items[active];
      if (item) {
        void choose(item);
      }
    }
  }

  const label = value.name || value.ticker;
  const [from] = brandColors(value.ticker);
  // Ссылка на список и `aria-controls` существуют только вместе: в загрузке и ошибке
  // списка нет, и ссылка на несуществующий узел диктору только мешает.
  const listVisible = failure === null && !loading && items.length > 0;

  return (
    <div ref={rootRef} className={`relative flex min-h-7 items-center ${open ? "z-40" : "z-20"}`}>
      <button
        ref={triggerRef}
        type="button"
        aria-label={label ? `Бумага: ${label}` : PICKER_PLACEHOLDER}
        aria-expanded={open}
        aria-haspopup="listbox"
        onClick={() => (open ? close() : setOpen(true))}
        className="flex items-center gap-2.5 whitespace-nowrap rounded-chip text-left text-white hover:bg-veil"
      >
        {value.ticker ? (
          <span
            className="grid size-7 flex-none place-items-center rounded-full bg-white text-logo font-bold"
            style={{ color: from }}
            aria-hidden="true"
          >
            {logoText(value.ticker)}
          </span>
        ) : null}
        <span className="text-body">{label || PICKER_PLACEHOLDER}</span>
        {value.ticker ? (
          <span className="text-caption opacity-70">{value.ticker}</span>
        ) : null}
        <span aria-hidden="true" className="text-caption opacity-70">
          ▾
        </span>
      </button>

      {/* Панель выбора: поле ввода и строки каталога; рисуется поверх листа полей. */}
      {open ? (
        <div className="picker-panel absolute left-0 top-full z-30 mt-2 w-80 overflow-hidden rounded-field border border-border bg-base p-2 shadow-popup">
          {/* Поле живёт только внутри раскрытой панели: его «раскрыто» — состояние
              панели, а не литерал; закрытию соответствует размонтирование. */}
          <input
            ref={inputRef}
            role="combobox"
            aria-label={PICKER_SEARCH_LABEL}
            aria-expanded={open}
            aria-controls={listVisible ? listId : undefined}
            aria-activedescendant={listVisible && items[active] ? `${listId}-${active}` : undefined}
            aria-autocomplete="list"
            autoComplete="off"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder={PICKER_QUERY_PLACEHOLDER}
            className="h-field w-full rounded-field bg-field px-3 text-body text-text outline-none placeholder:text-text-3"
          />

          {failure ? (
            <div role="alert" className="px-2 py-3">
              <p className="text-caption text-text-2">{failure.message}</p>
              <button
                type="button"
                onClick={retry}
                className="mt-2 text-caption font-medium text-link hover:text-link-hover"
              >
                {PICKER_RETRY}
              </button>
            </div>
          ) : (
            <>
              {/* Живой регион: «Ищем бумагу...» и приход результатов слышны диктору (C-024). */}
              <div aria-live="polite" role="status">
                {loading ? (
                  <p className="px-2 py-3 text-caption text-text-3">{PICKER_LOADING}</p>
                ) : items.length === 0 ? (
                  <p className="px-2 py-3 text-caption text-text-3">{PICKER_EMPTY_HINT}</p>
                ) : (
                  <p className="sr-only">{pickerFound(items.length)}</p>
                )}
              </div>
              {listVisible ? (
                <ul id={listId} role="listbox" aria-label={PICKER_LIST_LABEL} className="mt-2 max-h-72 overflow-auto">
                  {items.map((item, index) => (
                    <li
                      key={item.instrumentUid}
                      id={`${listId}-${index}`}
                      role="option"
                      aria-selected={index === active}
                      onMouseDown={(event) => event.preventDefault()}
                      onMouseEnter={() => setActive(index)}
                      onClick={() => void choose(item)}
                      className={`cursor-pointer overflow-hidden rounded-inner px-2 py-2 ${index === active ? "bg-field" : ""}`}
                    >
                      <Summary item={item} picking={pickingUid === item.instrumentUid} />
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          )}

          {pickFailure ? (
            <p role="alert" className="px-2 pt-2 text-caption text-negative">
              {pickFailure.message}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/** Строка списка: тикер, имя, класс, лот и метки доступности. */
function Summary({ item, picking }: { item: InstrumentSummary; picking: boolean }): ReactElement {
  return (
    <span className="flex items-center gap-2.5">
      <span
        className="grid size-7 flex-none place-items-center rounded-full bg-field text-logo font-bold"
        style={{ color: brandColors(item.ticker)[0] }}
        aria-hidden="true"
      >
        {logoText(item.ticker)}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-body text-text">{picking ? `${item.name}...` : item.name}</span>
        <span className="flex min-w-0 flex-wrap items-center gap-x-1.5 text-caption text-text-3">
          <span className="min-w-0 truncate font-medium">{item.ticker}</span>
          <span aria-hidden="true">·</span>
          <span>{INSTRUMENT_KIND_LABELS[item.kind]}</span>
          {item.lotSize !== null ? (
            <>
              <span aria-hidden="true">·</span>
              <span>лот {item.lotSize}</span>
            </>
          ) : null}
        </span>
        {item.forQualInvestor || item.weekend ? (
          <span className="mt-1 flex flex-wrap gap-1.5">
            {item.forQualInvestor ? <Mark tone="warning">{PICKER_QUAL_MARK}</Mark> : null}
            {item.weekend ? <Mark tone="info">{PICKER_WEEKEND_MARK}</Mark> : null}
          </span>
        ) : null}
      </span>
    </span>
  );
}

function Mark({ tone, children }: { tone: "warning" | "info"; children: ReactNode }): ReactElement {
  const colors = tone === "warning" ? "bg-warning-pale text-text-2" : "bg-info-pale text-text-2";
  return <span className={`rounded-chip px-1.5 py-0.5 text-caption ${colors}`}>{children}</span>;
}
