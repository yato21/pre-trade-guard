import type { ReactElement } from "react";

import type { OrderType } from "../../../api/types";
import { ORDER_TYPE_OPTIONS } from "../../../domain/order";
import Dropdown from "../../ui/Dropdown";

const CHIP_LABELS: Record<OrderType, string> = {
  limit: "Лимитная заявка",
  market: "Рыночная заявка",
  bestprice: "Лучшая цена",
};

export interface TypeChipProps {
  value: OrderType;
  onChange: (value: OrderType) => void;
}

/** Тип заявки: пилюля 36 в высоту, список открывается поверх листа. */
export default function TypeChip({ value, onChange }: TypeChipProps): ReactElement {
  return (
    <Dropdown
      value={value}
      options={ORDER_TYPE_OPTIONS.map((option) => ({
        value: option.value,
        label: CHIP_LABELS[option.value] ?? option.label,
      }))}
      onChange={(next) => onChange(next as OrderType)}
      label="Тип заявки"
      className="w-fit"
      triggerClassName="inline-flex h-9 items-center gap-1.5 rounded-pill bg-field pl-3 pr-3 text-body font-medium text-text outline-none hover:bg-field-hover focus-visible:ring-2 focus-visible:ring-link"
    />
  );
}
