import { useId } from "react";
import type { ReactElement } from "react";

import type { AsIsExecution } from "../../../api/types";
import { formatCoverage, formatNumber } from "../format";
import MetricRow from "./MetricRow";

export interface ExecutionSectionProps {
  execution: AsIsExecution;
  priceUnit: string;
}

export default function ExecutionSection({ execution, priceUnit }: ExecutionSectionProps): ReactElement {
  const titleId = useId();
  const noFill = execution.filledLots <= 0;
  const partial = !noFill && execution.coverage < 1;

  return (
    <section className="check-card__section" aria-labelledby={titleId}>
      <h3 className="check-card__section-title" id={titleId}>
        Исполнение
      </h3>
      {noFill ? (
        <p className="check-card__execution-note" role="status">
          Сейчас не исполнится: в стакане нет уровней в пределах лимита. Заявка может остаться в очереди.
        </p>
      ) : null}
      {partial ? (
        <p className="check-card__execution-note" role="status">
          Исполнение частичное: остаток заявки не входит в покрытие стакана.
        </p>
      ) : null}
      <dl className="check-card__list">
        {!noFill ? <MetricRow label="VWAP" value={execution.vwap} unit={priceUnit} /> : null}
        {!noFill ? (
          <MetricRow label="Проскальзывание" value={formatNumber(execution.slippageBps)} unit="б.п." />
        ) : null}
        {!noFill ? <MetricRow label="Худшая цена" value={execution.worstPrice} unit={priceUnit} /> : null}
        <MetricRow label="Покрытие стакана" value={formatCoverage(execution.coverage)} />
        <MetricRow label="Заполнено, лотов" value={formatNumber(execution.filledLots)} />
      </dl>
    </section>
  );
}
