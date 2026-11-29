import type { ReactElement } from "react";

import type { Direction } from "../../../api/types";
import { DIRECTION_OPTIONS } from "../../../domain/order";

export interface DirectionSwitchProps {
  value: Direction;
  onChange: (value: Direction) => void;
}

/**
 * Направление сделки: две пилюли в общей подложке, как переключатели их
 * дизайна. Нужно, чтобы продажа оставалась доступной: в их приложении
 * направление приходит из карточки бумаги, у нас карточки пока нет.
 */
export default function DirectionSwitch({
  value,
  onChange,
}: DirectionSwitchProps): ReactElement {
  return (
    <div
      role="group"
      aria-label="Направление"
      className="inline-flex h-9 items-center gap-0.5 rounded-pill bg-field p-0.5"
    >
      {DIRECTION_OPTIONS.map((option) => {
        const selected = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={selected}
            onClick={() => onChange(option.value)}
            className={`h-8 rounded-pill px-3 text-body ${
              selected
                ? "bg-base font-medium text-text shadow-s"
                : "text-text-2 hover:text-text"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
