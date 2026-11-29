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
      <div className="flex h-field min-w-0 flex-1 items-center rounded-field bg-field pl-3 pr-1.5">
        <input
          inputMode="numeric"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          aria-label="Количество"
          placeholder="0"
          className="min-w-0 flex-1 bg-transparent text-title tabular-nums text-text outline-none placeholder:text-text-3"
        />
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={() => onStep(-1)}
            aria-label="Меньше"
            className="size-stepper rounded-inner bg-base text-glyph leading-none text-text shadow-s active:bg-base-alt"
          >
            −
          </button>
          <button
            type="button"
            onClick={() => onStep(1)}
            aria-label="Больше"
            className="size-stepper rounded-inner bg-base text-glyph leading-none text-text shadow-s active:bg-base-alt"
          >
            +
          </button>
        </div>
      </div>
      <div className="grid h-field w-unit flex-none place-items-center rounded-field bg-field text-unit text-text">
        лот
      </div>
    </div>
  );
}
