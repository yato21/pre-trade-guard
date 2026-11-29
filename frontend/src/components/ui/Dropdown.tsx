import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, ReactElement } from "react";

export interface DropdownOption {
  value: string;
  label: string;
  /** Подпись справа: класс бумаги, тип счёта и прочее. */
  hint?: string;
}

export interface DropdownProps {
  value: string;
  options: DropdownOption[];
  onChange: (value: string) => void;
  /** Доступное имя списка: «Тип заявки», «Счёт». */
  label: string;
  placeholder?: string;
  /** Обёртка: выравнивание и z-index — список рисуется поверх листа. */
  className?: string;
  triggerClassName?: string;
  caretClassName?: string;
  disabled?: boolean;
}

const MENU =
  "absolute left-0 z-30 mt-1 max-h-72 w-max min-w-full overflow-auto rounded-inner border border-border bg-base py-1 shadow-popup";

/**
 * Список их экрана: кнопка-триггер со своим видом (пилюля типа заявки или
 * строка счёта) и всплывающий список под ней. Клавиатура, Escape и клик вне
 * закрывают список, выбранный пункт помечен.
 */
export default function Dropdown({
  value,
  options,
  onChange,
  label,
  placeholder = "Не выбрано",
  className = "",
  triggerClassName = "",
  caretClassName = "text-caption text-text-2",
  disabled = false,
}: DropdownProps): ReactElement {
  const listId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);

  const selected = useMemo(
    () => options.find((option) => option.value === value),
    [options, value],
  );

  const focusTrigger = useCallback(() => {
    rootRef.current?.querySelector("button")?.focus();
  }, []);

  useEffect(() => {
    if (!open) {
      return;
    }
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);

  function openList(): void {
    setActive(Math.max(0, options.findIndex((option) => option.value === value)));
    setOpen(true);
  }

  function choose(option: DropdownOption): void {
    onChange(option.value);
    setOpen(false);
    focusTrigger();
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLDivElement>): void {
    if (event.key === "Escape") {
      setOpen(false);
      focusTrigger();
      return;
    }
    if (event.key === "Tab") {
      setOpen(false);
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) {
        openList();
        return;
      }
      setActive((previous) =>
        event.key === "ArrowDown"
          ? Math.min(previous + 1, options.length - 1)
          : Math.max(previous - 1, 0),
      );
      return;
    }
    if ((event.key === "Enter" || event.key === " ") && open) {
      event.preventDefault();
      const option = options[active];
      if (option) {
        choose(option);
      }
    }
  }

  return (
    <div ref={rootRef} className={`relative ${className}`.trim()} onKeyDown={handleKeyDown}>
      {/* Активный пункт объявляется с кнопки: фокус остаётся на ней, список не фокусируется. */}
      <button
        type="button"
        role="combobox"
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-activedescendant={open ? `${listId}-${active}` : undefined}
        disabled={disabled}
        onClick={() => (open ? setOpen(false) : openList())}
        className={triggerClassName}
      >
        <span className="truncate">{selected?.label ?? placeholder}</span>
        <span aria-hidden="true" className={caretClassName}>
          ▾
        </span>
      </button>
      {open && options.length > 0 ? (
        <ul id={listId} role="listbox" aria-label={label} className={MENU}>
          {options.map((option, index) => (
            <li
              key={option.value}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={option.value === value}
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setActive(index)}
              onClick={() => choose(option)}
              className={`flex min-h-11 cursor-pointer items-center gap-3 px-3.5 text-body text-text ${
                index === active ? "bg-field" : ""
              }`}
            >
              <span className="truncate">{option.label}</span>
              <span className="ml-auto flex items-center gap-3">
                {option.hint ? (
                  <span className="text-caption text-text-3">{option.hint}</span>
                ) : null}
                <span
                  aria-hidden="true"
                  className={`text-caption text-link ${option.value === value ? "" : "invisible"}`}
                >
                  ✓
                </span>
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
