import { useId } from "react";
import type { ReactElement } from "react";

import type { IsExecution } from "../../../api/types";
import { formatNumber } from "../format";
import MetricRow from "./MetricRow";

export interface IsSectionProps {
  execution: IsExecution;
  priceUnit: string;
}

export default function IsSection({ execution, priceUnit }: IsSectionProps): ReactElement {
  const titleId = useId();

  return (
    <section className="check-card__section" aria-labelledby={titleId}>
      <h3 className="check-card__section-title" id={titleId}>
        Разложение IS
      </h3>
      <dl className="check-card__list">
        <MetricRow label="Задержка" value={formatNumber(execution.delayBps)} unit="б.п." />
        <MetricRow label="Влияние" value={formatNumber(execution.impactBps)} unit="б.п." />
        <MetricRow label="Неисполненная часть" value={formatNumber(execution.opportunityBps)} unit="б.п." />
        <MetricRow label="Комиссии" value={formatNumber(execution.feesBps)} unit="б.п." />
        <div className="check-card__row check-card__row--total">
          <dt>Итог</dt>
          <dd className="check-card__total">
            <span>
              <span className="check-card__value num">{formatNumber(execution.totalBps)}</span>{" "}
              <span className="check-card__unit">б.п.</span>
            </span>
            <span>
              <span className="check-card__value num">{execution.totalRub}</span>{" "}
              <span className="check-card__unit">{priceUnit}</span>
            </span>
          </dd>
        </div>
      </dl>
    </section>
  );
}
