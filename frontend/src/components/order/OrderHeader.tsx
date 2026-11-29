import { type ReactElement } from "react";

import { type Account } from "@/api/types";
import { brandColors, logoText } from "@/lib/brand";
import { price } from "@/lib/format";
import { type InstrumentView } from "@/components/order/instrument";
import Dropdown from "@/components/ui/Dropdown";

export interface OrderHeaderProps {
  title: string;
  instrument: InstrumentView;
  accounts: Account[];
  accountId: string;
  onAccountChange: (accountId: string) => void;
  onBack: () => void;
  onBook: () => void;
  onCheck: () => void;
  /** Точка на «Проверке»: заявка требует внимания (предупреждение или отказ). */
  attention: boolean;
}

/**
 * Шапка их экрана заявки: фирменный цвет бумаги, название и цена, две точки
 * входа («Стакан» и «Проверка») и строка счёта. Высота до листа — 230 CSS px.
 */
export default function OrderHeader({
  title,
  instrument,
  accounts,
  accountId,
  onAccountChange,
  onBack,
  onBook,
  onCheck,
  attention,
}: OrderHeaderProps): ReactElement {
  const [from, to] = brandColors(instrument.ticker);

  return (
    <header
      className="relative px-sheet pb-15 pt-3.5 text-white xs:pb-17"
      style={{ background: `linear-gradient(150deg, ${from} 0%, ${to} 78%)` }}
    >
      <div className="flex min-h-8 items-center">
        <button
          type="button"
          onClick={onBack}
          aria-label="Назад"
          className="rounded-chip px-1.5 py-1 text-glyph leading-none"
        >
          ‹
        </button>
        <span className="absolute left-1/2 -translate-x-1/2 text-title font-medium">{title}</span>
      </div>

      <div className="mt-4.5 flex items-center gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2.5 whitespace-nowrap">
            <span
              className="grid size-7 flex-none place-items-center rounded-full bg-white text-logo font-bold"
              style={{ color: from }}
              aria-hidden="true"
            >
              {logoText(instrument.ticker)}
            </span>
            <span className="text-body">{instrument.name}</span>
          </div>
          <div className="mt-1 whitespace-nowrap font-numbers text-price-sm font-bold tabular-nums tracking-tight xs:text-price">
            {instrument.price ? `${price(instrument.price)} ₽` : "—"}
          </div>
        </div>

        <div className="ml-auto flex items-center gap-2">
          <button
            type="button"
            onClick={onBook}
            className="inline-flex h-11 items-center gap-1.5 rounded-pill bg-veil px-4 text-body text-white hover:bg-veil-hover"
          >
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
              <path
                d="M2 9V5m4 6V2m4 7V6"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
              />
            </svg>
            Стакан
          </button>
          <button
            type="button"
            onClick={onCheck}
            className="inline-flex h-11 items-center gap-1.5 rounded-pill bg-white px-4 text-body font-medium text-text hover:bg-base-alt"
          >
            <span
              className={`size-2 rounded-full ${attention ? "bg-warning" : "bg-transparent"}`}
              aria-hidden="true"
            />
            Проверка
          </button>
        </div>
      </div>

      {/* Список счёта рисуется поверх листа: он выше по z-index, чем лист полей. */}
      <Dropdown
        value={accountId}
        options={accounts.map((account) => ({ value: account.id, label: account.name }))}
        onChange={onAccountChange}
        label="Счёт"
        placeholder="Счёт не загружен"
        disabled={accounts.length === 0}
        className="z-20 mt-4.5 w-full"
        triggerClassName="flex w-full items-center gap-2 rounded-inner bg-veil px-3.5 py-3 text-left text-body text-white outline-none hover:bg-veil-hover focus-visible:ring-2 focus-visible:ring-veil-ring disabled:hover:bg-veil"
        caretClassName="ml-auto text-body opacity-70"
      />
    </header>
  );
}
