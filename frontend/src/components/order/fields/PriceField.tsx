import { useId } from "react";
import type { ReactElement } from "react";

export interface PriceFieldProps {
  label: string;
  value: string;
  editable: boolean;
  hint?: string | null;
  /** Текст ошибки: показывается под полем и связывается с ним. */
  error?: string | null;
  onChange: (value: string) => void;
}

/** Поле цены: 56 в высоту, радиус 16, серый фон — как их поля заявки. */
export default function PriceField({
  label,
  value,
  editable,
  hint = null,
  error = null,
  onChange,
}: PriceFieldProps): ReactElement {
  const errorId = useId();

  return (
    <div className="mt-3">
      <label
        className={`flex h-field flex-col justify-center rounded-field bg-field px-3${
          error ? " ring-1 ring-negative" : ""
        }`}
      >
        <span className="text-label text-text-2">{label}</span>
        {editable ? (
          <input
            inputMode="decimal"
            value={value}
            onChange={(event) => onChange(event.target.value)}
            className="w-full bg-transparent text-title text-text outline-none"
            aria-label={label}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
          />
        ) : (
          <span className="text-title text-text">{hint ?? "По рынку"}</span>
        )}
      </label>
      {error ? (
        <p id={errorId} role="alert" className="mt-1 text-caption text-negative">
          {error}
        </p>
      ) : null}
    </div>
  );
}
