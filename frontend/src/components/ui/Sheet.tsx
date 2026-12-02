import { type PointerEvent as ReactPointerEvent, type ReactElement, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { useMediaQuery } from "@/hooks/useMediaQuery";

/** Их брейкпоинт: до 1024 — нижний лист, от 1024 — панель справа. */
const PANEL_QUERY = "(min-width: 1024px)";

/** Свайп вниз закрывает лист, если утащили дальше этого. */
const CLOSE_DRAG_PX = 96;

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

interface SheetProps {
  open: boolean;
  onClose: () => void;
  /** Подпись для экранного диктора: видимого заголовка у листа нет. */
  label: string;
  children: ReactNode;
}

/**
 * Один компонент на два режима: нижний лист до 1024 и панель от 1024.
 * Знает про скрим, жесты, Escape, блокировку прокрутки и фокус — и только он:
 * содержимое (карточка, выбор бумаги) про это не знает.
 */
export default function Sheet({ open, onClose, label, children }: SheetProps): ReactElement | null {
  const panelMode = useMediaQuery(PANEL_QUERY);
  const panelRef = useRef<HTMLDivElement>(null);
  const openerRef = useRef<Element | null>(null);
  const startYRef = useRef<number | null>(null);
  const [drag, setDrag] = useState(0);
  const labelId = useId();

  useEffect(() => {
    if (!open) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key === "Tab") {
        trapFocus(event, panelRef.current);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) {
      return;
    }
    openerRef.current = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panelRef.current?.focus();
    return () => {
      document.body.style.overflow = previousOverflow;
      const opener = openerRef.current;
      if (opener instanceof HTMLElement) {
        opener.focus();
      }
    };
  }, [open]);

  if (!open) {
    return null;
  }

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (panelMode) {
      return;
    }
    startYRef.current = event.clientY;
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (startYRef.current === null) {
      return;
    }
    setDrag(Math.max(0, event.clientY - startYRef.current));
  };

  const onPointerUp = () => {
    if (startYRef.current === null) {
      return;
    }
    const moved = drag;
    startYRef.current = null;
    setDrag(0);
    if (moved > CLOSE_DRAG_PX) {
      onClose();
    }
  };

  return createPortal(
    <>
      <div
        className="fixed inset-0 z-40 bg-scrim"
        data-testid="sheet-scrim"
        onClick={onClose}
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelId}
        tabIndex={-1}
        className={[
          "sheet-panel fixed inset-x-0 bottom-0 z-50 flex flex-col bg-base",
          "rounded-t-sheet lg:inset-y-0 lg:left-auto lg:right-0 lg:w-panel lg:rounded-none lg:shadow-panel",
          drag > 0 ? "" : "transition-transform duration-200",
        ].join(" ")}
        style={panelMode || drag === 0 ? undefined : { transform: `translateY(${drag}px)` }}
      >
        <span id={labelId} className="sr-only">
          {label}
        </span>
        {panelMode ? (
          <button
            type="button"
            className="absolute right-3 top-3 flex size-11 items-center justify-center rounded-full text-xl leading-none text-text-2 hover:bg-field focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-info"
            onClick={onClose}
            aria-label="Закрыть"
          >
            ×
          </button>
        ) : (
          <div
            className="mx-auto flex size-11 flex-none cursor-grab touch-none items-center justify-center"
            data-testid="sheet-grip"
            aria-hidden="true"
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={onPointerUp}
          >
            <span className="h-1 w-9 rounded-full bg-border" />
          </div>
        )}
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">{children}</div>
      </div>
    </>,
    document.body,
  );
}

function trapFocus(event: KeyboardEvent, panel: HTMLElement | null): void {
  if (!panel) {
    return;
  }
  const items = Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
  if (items.length === 0) {
    event.preventDefault();
    panel.focus();
    return;
  }
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement;

  if (event.shiftKey && (active === first || active === panel)) {
    event.preventDefault();
    last.focus();
    return;
  }
  if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}
