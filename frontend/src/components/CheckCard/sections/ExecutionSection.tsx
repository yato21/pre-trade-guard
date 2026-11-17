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

  return (
    <section className="check-card__section" aria-labelledby={titleId}>
      <h3 className="check-card__section-title" id={titleId}>
        Исполнение
      </h3>
      <dl className="check-card__list">
        <MetricRow label="VWAP" value={execution.vwap} unit={priceUnit} />
        <MetricRow label="Проскальзывание" value={formatNumber(execution.slippageBps)} unit="б.п." />
        <MetricRow label="Худшая цена" value={execution.worstPrice} unit={priceUnit} />
        <MetricRow label="Покрытие стакана" value={formatCoverage(execution.coverage)} />
        <MetricRow label="Заполнено, лотов" value={formatNumber(execution.filledLots)} />
      </dl>
    </section>
  );
}
