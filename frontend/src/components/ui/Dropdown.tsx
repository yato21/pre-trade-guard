import { useId, useMemo, useRef, useState } from "react";
import type { ChangeEvent, KeyboardEvent } from "react";

import "./ui.css";

export interface DropdownOption {
  value: string;
  label?: string;
  hint?: string;
}

export interface DropdownProps {
  id: string;
  value: string;
  options: DropdownOption[];
  onChange: (value: string) => void;
  searchable?: boolean;
  placeholder?: string;
  disabled?: boolean;
  invalid?: boolean;
  describedBy?: string;
  autoComplete?: string;
}

export default function Dropdown({
  id,
  value,
  options,
  onChange,
  searchable = false,
  placeholder,
  disabled = false,
  invalid = false,
  describedBy,
  autoComplete = "off",
}: DropdownProps): React.ReactElement {
  const listId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [typed, setTyped] = useState(false);

  const selected = options.find((option) => option.value === value);
  const text = searchable ? value : selected?.label ?? (value || "");

  const filtered = useMemo(() => {
    const query = searchable && typed ? value.trim().toUpperCase() : "";
    if (!query) {
      return options;
    }
    const matches = options.filter((option) =>
      `${option.label ?? option.value} ${option.value}`.toUpperCase().includes(query),
    );
    return [...matches].sort((left, right) => {
      const leftStarts = (left.label ?? left.value).toUpperCase().startsWith(query) ? 0 : 1;
      const rightStarts = (right.label ?? right.value).toUpperCase().startsWith(query) ? 0 : 1;
      return leftStarts - rightStarts;
    });
  }, [options, searchable, typed, value]);

  function choose(option: DropdownOption) {
    onChange(option.value);
    setOpen(false);
    setActive(-1);
    setTyped(false);
    inputRef.current?.focus();
  }

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    if (!searchable) {
      return;
    }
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
    <div className="ui-dropdown">
      <input
        ref={inputRef}
        id={id}
        className="ui-control"
        type="text"
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete={searchable ? "list" : "none"}
        aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
        aria-invalid={invalid ? "true" : undefined}
        aria-describedby={describedBy}
        autoComplete={autoComplete}
        spellCheck={searchable ? false : undefined}
        readOnly={!searchable}
        placeholder={placeholder}
        value={text}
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
        <ul className="ui-dropdown__list" id={listId} role="listbox" aria-label="Варианты">
          {filtered.map((option, index) => (
            <li
              key={option.value}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === active}
              className={`ui-dropdown__option${index === active ? " ui-dropdown__option--active" : ""}`}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => choose(option)}
            >
              <span>{option.label ?? option.value}</span>
              {option.hint ? <span className="ui-dropdown__hint">{option.hint}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
