import { type ReactElement } from "react";

import { type Account, type InstrumentCard } from "@/api/types";
import { brandColors } from "@/lib/brand";
import { HEADER_LABELS } from "@/lib/labels";
import { currencySign, price } from "@/lib/format";
import { type InstrumentView } from "@/components/order/instrument";
import Dropdown from "@/components/ui/Dropdown";
import InstrumentPicker from "./InstrumentPicker";

interface OrderHeaderProps {
  title: string;
  instrument: InstrumentView;
  accounts: Account[];
  accountId: string;
  onAccountChange: (accountId: string) => void;
  /** Бумагу выбирают в шапке: карточка выбранной бумаги приходит из каталога (C-024). */
  onSelectInstrument: (card: InstrumentCard) => void;
  onBack: () => void;
  onBook: () => void;
  onCheck: () => void;
  /** Точка на «Проверке»: заявка требует внимания (предупреждение или отказ). */
  attention: boolean;
}

/**
 * Шапка их экрана заявки: выбор бумаги, её цена, две точки входа («Стакан» и
 * «Проверка») и строка счёта. Высота до листа — 230 CSS px.
 */
export default function OrderHeader({
  title,
  instrument,
  accounts,
  accountId,
  onAccountChange,
  onSelectInstrument,
  onBack,
  onBook,
  onCheck,
  attention,
}: OrderHeaderProps): ReactElement {
  // Цвет шапки выводится из тикера детерминированно: брендовых цветов API не отдаёт.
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
          aria-label={HEADER_LABELS.back}
          className="rounded-chip px-1.5 py-1 text-glyph leading-none"
        >
          ‹
        </button>
        <span className="absolute left-1/2 -translate-x-1/2 text-title font-medium">{title}</span>
      </div>

      <div className="mt-4.5 flex items-center gap-3">
        <div className="min-w-0">
          <InstrumentPicker value={instrument} onSelect={onSelectInstrument} />
          <div className="mt-1 whitespace-nowrap font-numbers text-price-sm font-bold tabular-nums tracking-tight xs:text-price">
            {instrument.price ? `${price(instrument.price)} ${currencySign(instrument.currency)}` : "—"}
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
            {HEADER_LABELS.book}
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
            {HEADER_LABELS.check}
          </button>
        </div>
      </div>

      {/* Список счёта рисуется поверх листа: он выше по z-index, чем лист полей. */}
      <Dropdown
        value={accountId}
        options={accounts.map((account) => ({ value: account.id, label: account.name }))}
        onChange={onAccountChange}
        label={HEADER_LABELS.account}
        placeholder={HEADER_LABELS.accountEmpty}
        disabled={accounts.length === 0}
        className="z-20 mt-4.5 w-full"
        triggerClassName="flex w-full items-center gap-2 rounded-inner bg-veil px-3.5 py-3 text-left text-body text-white outline-none hover:bg-veil-hover focus-visible:ring-2 focus-visible:ring-veil-ring disabled:hover:bg-veil"
        caretClassName="ml-auto text-body opacity-70"
      />
    </header>
  );
}
