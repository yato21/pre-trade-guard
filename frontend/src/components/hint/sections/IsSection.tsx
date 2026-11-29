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
    <section className="hint-card__section" aria-labelledby={titleId}>
      <h3 className="hint-card__section-title" id={titleId}>
        Разложение IS
      </h3>
      <dl className="hint-card__list">
        <MetricRow label="Задержка" value={formatNumber(execution.delayBps)} unit="б.п." />
        <MetricRow label="Влияние" value={formatNumber(execution.impactBps)} unit="б.п." />
        <MetricRow label="Неисполненная часть" value={formatNumber(execution.opportunityBps)} unit="б.п." />
        <MetricRow label="Комиссии" value={formatNumber(execution.feesBps)} unit="б.п." />
        <div className="hint-card__row hint-card__row--total">
          <dt>Итог</dt>
          <dd className="hint-card__total">
            <span>
              <span className="hint-card__value num">{formatNumber(execution.totalBps)}</span>{" "}
              <span className="hint-card__unit">б.п.</span>
            </span>
            <span>
              <span className="hint-card__value num">{execution.totalRub}</span>{" "}
              <span className="hint-card__unit">{priceUnit}</span>
            </span>
          </dd>
        </div>
      </dl>
    </section>
  );
}
