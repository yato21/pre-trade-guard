import { type ReactElement } from "react";

import { type DividendFacts, type DividendRecord } from "@/api/types";
import { currencySign, formatDate, formatDaysUntil } from "@/lib/format";
import { CARD_SECTIONS } from "@/lib/labels";
import Section from "./Section";

interface DividendsSectionProps {
  dividends?: DividendFacts | null;
}

function nearestRow(nearest: DividendRecord) {
  const amount = nearest.amountPerShare
    ? `${nearest.amountPerShare} ${currencySign(nearest.currency ?? "rub")} на акцию`
    : null;
  const yieldText = nearest.yieldPercent ? `доходность ${nearest.yieldPercent}%` : null;
  const payout = [amount, yieldText].filter(Boolean).join(", ");
  return (
    <ul>
      <li>
        Последний день покупки с дивидендом: {formatDate(nearest.lastBuyDate)}
        {formatDaysUntil(nearest.daysToLastBuy)}
      </li>
      <li>Отсечка реестра: {formatDate(nearest.recordDate)}{formatDaysUntil(nearest.daysToRecord)}</li>
      <li>Выплата: {formatDate(nearest.paymentDate)}{formatDaysUntil(nearest.daysToPayment)}</li>
      {payout ? <li>{payout}</li> : null}
      {nearest.estimated ? <li className="check-card__note">Часть дивидендных данных не проверена.</li> : null}
    </ul>
  );
}

export default function DividendsSection({ dividends }: DividendsSectionProps): ReactElement | null {
  if (!dividends) {
    return null;
  }
  if (!dividends.checked) {
    return (
      <Section title={CARD_SECTIONS.dividends}>
        <p className="check-card__note">Дивиденды не проверены: данные о них не получены.</p>
      </Section>
    );
  }
  if (!dividends.nearest) {
    return null;
  }

  return (
    <Section title={CARD_SECTIONS.dividends}>
      <p className="check-card__note">
        Ближайший дивиденд по данным брокера: последний день покупки, отсечка реестра и выплата.
      </p>
      {nearestRow(dividends.nearest)}
    </Section>
  );
}
