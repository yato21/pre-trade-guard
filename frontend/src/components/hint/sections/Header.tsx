import { type ReactElement } from "react";

import { type CheckResponse } from "@/api/types";
import { formatLots, currencyUnit, formatNumber, formatSignedPercent, formatSnapshot } from "@/lib/format";
import { CARD_TITLE, DIRECTION_LABELS, ORDER_TYPE_LABELS } from "@/lib/labels";
import Badge from "@/components/ui/Badge";

interface HeaderProps {
  check: CheckResponse;
  titleId: string;
  estimated: boolean;
}

export default function Header({ check, titleId, estimated }: HeaderProps): ReactElement {
  const price = check.order.price === null ? null : Number(check.order.price);
  const mid = Number(check.book.mid);
  const distance = price !== null && Number.isFinite(price) && Number.isFinite(mid) && mid > 0
    ? ((price - mid) / mid) * 100
    : null;
  const unit = currencyUnit(check.instrument.priceCurrency);

  return (
    <header className="check-card__header">
      <div className="check-card__identity">
        <h2 className="check-card__title" id={titleId}>
          {CARD_TITLE}
        </h2>
        <p className="check-card__instrument">
          <span className="check-card__ticker">{check.instrument.ticker}</span>
          <span className="check-card__class-code">{check.instrument.classCode}</span>
        </p>
      </div>
      <div className="check-card__meta">
        {estimated ? <Badge>оценка</Badge> : null}
        <p className="check-card__order">
          <span>{DIRECTION_LABELS[check.order.direction]}</span>
          <span aria-hidden="true">·</span>
          <span>{formatLots(check.order.quantity)}</span>
          <span aria-hidden="true">·</span>
          <span>{ORDER_TYPE_LABELS[check.order.orderType]}</span>
        </p>
        {price !== null ? (
          <p className="check-card__order">
            <span>Предел</span>
            <span className="num">{formatNumber(price)} {unit}</span>
            {distance !== null ? (
              <span>{formatSignedPercent(distance)} к середине</span>
            ) : null}
          </p>
        ) : null}
        <p className="check-card__snapshot">
          Снимок: <time dateTime={check.snapshotAt}>{formatSnapshot(check.snapshotAt)}</time>
        </p>
      </div>
    </header>
  );
}
