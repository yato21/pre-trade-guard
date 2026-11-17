import { useId, useMemo, useRef, useState } from "react";
import type { ChangeEvent, KeyboardEvent } from "react";

import "./ui.css";

export interface ComboboxOption {
  value: string;
  hint?: string;
}

export interface ComboboxProps {
  id: string;
  value: string;
  options: ComboboxOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  invalid?: boolean;
  describedBy?: string;
  autoComplete?: string;
  placeholder?: string;
}

export default function Combobox({
  id,
  value,
  options,
  onChange,
  disabled = false,
  invalid = false,
  describedBy,
  autoComplete = "off",
  placeholder,
}: ComboboxProps): React.ReactElement {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [typed, setTyped] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const filtered = useMemo(() => {
    const query = typed ? value.trim().toUpperCase() : "";
    if (!query) {
      return options;
    }
    const matches = options.filter((option) => option.value.toUpperCase().includes(query));
    return [...matches].sort((left, right) => {
      const leftStarts = left.value.toUpperCase().startsWith(query) ? 0 : 1;
      const rightStarts = right.value.toUpperCase().startsWith(query) ? 0 : 1;
      return leftStarts - rightStarts;
    });
  }, [options, typed, value]);

  function choose(option: ComboboxOption) {
    onChange(option.value);
    setOpen(false);
    setActive(-1);
    setTyped(false);
    inputRef.current?.focus();
  }

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    onChange(event.target.value);
    setOpen(true);
    setActive(-1);
    setTyped(true);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((previous) => Math.min(previous + 1, filtered.length - 1));
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      setActive((previous) => Math.max(previous - 1, 0));
      return;
    }
    if (event.key === "Enter" && open && active >= 0) {
      event.preventDefault();
      choose(filtered[active]);
      return;
    }
    if (event.key === "Escape") {
      setOpen(false);
      setActive(-1);
    }
  }

  return (
    <div className="ui-combobox">
      <input
        ref={inputRef}
        id={id}
        className="ui-control"
        type="text"
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
        aria-invalid={invalid ? "true" : undefined}
        aria-describedby={describedBy}
        autoComplete={autoComplete}
        spellCheck={false}
        placeholder={placeholder}
        value={value}
        onChange={handleChange}
        onFocus={() => {
          setOpen(true);
          setTyped(false);
        }}
        onBlur={() => setOpen(false)}
        onKeyDown={handleKeyDown}
        disabled={disabled}
      />
      {open && filtered.length > 0 ? (
        <ul className="ui-combobox__list" id={listId} role="listbox" aria-label="Подсказки тикера">
          {filtered.map((option, index) => (
            <li
              key={option.value}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === active}
              className={`ui-combobox__option${index === active ? " ui-combobox__option--active" : ""}`}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => choose(option)}
            >
              <span>{option.value}</span>
              {option.hint ? <span className="ui-combobox__hint">{option.hint}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
