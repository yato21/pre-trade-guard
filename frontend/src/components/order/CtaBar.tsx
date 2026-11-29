import { type ReactElement } from "react";

export interface CtaBarProps {
  label: string;
  caption: string;
  disabled: boolean;
  /** Отказ проверки: кнопка серая, но живая — она открывает разбор причины. */
  muted?: boolean;
  onClick: () => void;
}

/** Нижняя кнопка их экрана: 56 в высоту, радиус 16, во всю ширину, прижата к низу. */
export default function CtaBar({
  label,
  caption,
  disabled,
  muted = false,
  onClick,
}: CtaBarProps): ReactElement {
  return (
    <div className="fixed inset-x-0 bottom-0 z-10 bg-base px-sheet pb-4 pt-3">
      <button
        type="button"
        data-testid="order-cta"
        disabled={disabled}
        onClick={onClick}
        className={`h-cta w-full rounded-field text-title font-medium transition-colors ${muted ? "bg-field text-text hover:bg-field-hover" : "bg-brand text-text hover:bg-brand-hover active:bg-brand-press disabled:bg-field disabled:text-text-3"}`}
      >
        {label}
      </button>
      <p className="mt-2 text-center text-caption text-text-3">{caption}</p>
    </div>
  );
}
