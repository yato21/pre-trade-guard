import { useId } from "react";
import type { ReactElement } from "react";

import type { DividendFacts, DividendRecord } from "../../../api/types";

export interface DividendsSectionProps {
  dividends?: DividendFacts | null;
}

function formatDate(value?: string | null): string {
  if (!value) {
    return "—";
  }
  const [year, month, day] = value.split("-");
  return year && month && day ? `${day}.${month}.${year}` : value;
}

function daysLabel(days?: number | null): string {
  if (days === null || days === undefined) {
    return "";
  }
  if (days === 0) {
    return " (сегодня)";
  }
  const word = days % 10 === 1 && days % 100 !== 11 ? "день" : "дней";
  return ` (через ${days} ${word})`;
}

function nearestRow(nearest: DividendRecord) {
  const amount = nearest.amountPerShare ? `${nearest.amountPerShare} ₽ на акцию` : null;
  const yieldText = nearest.yieldPercent ? `доходность ${nearest.yieldPercent}%` : null;
  const payout = [amount, yieldText].filter(Boolean).join(", ");
  return (
    <ul className="check-card__dividends">
      <li>
        Последний день покупки с дивидендом: {formatDate(nearest.lastBuyDate)}
        {daysLabel(nearest.daysToLastBuy)}
      </li>
      <li>Отсечка реестра: {formatDate(nearest.recordDate)}{daysLabel(nearest.daysToRecord)}</li>
      <li>Выплата: {formatDate(nearest.paymentDate)}{daysLabel(nearest.daysToPayment)}</li>
      {payout ? <li>{payout}</li> : null}
      {nearest.estimated ? <li className="check-card__note">Часть дивидендных данных не проверена.</li> : null}
    </ul>
  );
}

export default function DividendsSection({ dividends }: DividendsSectionProps): ReactElement | null {
  const titleId = useId();

  if (!dividends) {
    return null;
  }
  if (!dividends.checked) {
    return (
      <section className="check-card__section" aria-labelledby={titleId}>
        <h3 className="check-card__section-title" id={titleId}>
          Дивиденды
        </h3>
        <p className="check-card__note">Дивиденды не проверены: данные о них не получены.</p>
      </section>
    );
  }
  if (!dividends.nearest) {
    return null;
  }

  return (
    <section className="check-card__section" aria-labelledby={titleId}>
      <h3 className="check-card__section-title" id={titleId}>
        Дивиденды
      </h3>
      <p className="check-card__note">
        Ближайший дивиденд по данным брокера: последний день покупки, отсечка реестра и выплата.
      </p>
      {nearestRow(dividends.nearest)}
    </section>
  );
}
