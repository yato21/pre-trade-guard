import type { ReactElement } from "react";

export interface QuantityFieldProps {
  value: string;
  onChange: (value: string) => void;
  onStep: (delta: number) => void;
}

/** Количество: поле с шагом 44×44 и единицей 60×56 — метрики их экрана. */
export default function QuantityField({
  value,
  onChange,
  onStep,
}: QuantityFieldProps): ReactElement {
  return (
    <div className="mt-3 flex gap-2">
      <div className="flex h-field min-w-0 flex-1 items-center rounded-l bg-field pl-3 pr-1">
        <input
          inputMode="numeric"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          aria-label="Количество"
          placeholder="0"
          className="min-w-0 flex-1 bg-transparent text-title font-medium tabular-nums text-text outline-none placeholder:text-text-3"
        />
        <div className="flex gap-1">
          <button
            type="button"
            onClick={() => onStep(-1)}
            aria-label="Меньше"
            className="size-stepper rounded-m bg-base/70 text-xl leading-none text-text transition-colors hover:bg-base"
          >
            −
          </button>
          <button
            type="button"
            onClick={() => onStep(1)}
            aria-label="Больше"
            className="size-stepper rounded-m bg-base/70 text-xl leading-none text-text transition-colors hover:bg-base"
          >
            +
          </button>
        </div>
      </div>
      <div className="grid h-field w-unit flex-none place-items-center rounded-l bg-field text-body text-text-2">
        шт
      </div>
    </div>
  );
}
