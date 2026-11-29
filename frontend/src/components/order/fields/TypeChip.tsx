import type { ReactElement } from "react";

import type { OrderType } from "../../../api/types";
import { ORDER_TYPE_OPTIONS } from "../../../domain/order";

const CHIP_LABELS: Record<OrderType, string> = {
  limit: "Лимитная заявка",
  market: "Рыночная заявка",
  bestprice: "Лучшая цена",
};

export interface TypeChipProps {
  value: OrderType;
  onChange: (value: OrderType) => void;
}

/** Тип заявки: пилюля 36 в высоту, как у них; выбор — системный список. */
export default function TypeChip({ value, onChange }: TypeChipProps): ReactElement {
  return (
    <div className="relative inline-flex w-fit self-start">
      <select
        aria-label="Тип заявки"
        value={value}
        onChange={(event) => onChange(event.target.value as OrderType)}
        className="h-9 appearance-none rounded-pill bg-field pl-3 pr-8 text-body font-medium text-text outline-none focus-visible:ring-2 focus-visible:ring-link"
      >
        {ORDER_TYPE_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>
            {CHIP_LABELS[option.value] ?? option.label}
          </option>
        ))}
      </select>
      <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-body text-text-2" aria-hidden="true">
        ▾
      </span>
    </div>
  );
}
