import type { ReactElement } from "react";

export interface PriceFieldProps {
  label: string;
  value: string;
  editable: boolean;
  hint?: string | null;
  onChange: (value: string) => void;
}

/** Поле цены: 56 в высоту, радиус 16, серый фон — как их поля заявки. */
export default function PriceField({
  label,
  value,
  editable,
  hint = null,
  onChange,
}: PriceFieldProps): ReactElement {
  return (
    <label className="mt-3 flex h-field flex-col justify-center rounded-field bg-field px-3">
      <span className="text-label text-text-2">{label}</span>
      {editable ? (
        <input
          inputMode="decimal"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className="w-full bg-transparent text-title text-text outline-none"
          aria-label={label}
        />
      ) : (
        <span className="text-title text-text">{hint ?? "По рынку"}</span>
      )}
    </label>
  );
}
