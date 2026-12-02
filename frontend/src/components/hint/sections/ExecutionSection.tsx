import { type ReactElement } from "react";

import { CARD_SECTIONS, HINT_TEXT } from "@/lib/labels";
import { type HintView } from "../hint-view";
import Section from "./Section";

interface ExecutionSectionProps {
  execution: HintView["execution"];
}

export default function ExecutionSection({ execution }: ExecutionSectionProps): ReactElement {
  return (
    <Section
      title={CARD_SECTIONS.execution}
      status={execution.status}
      meta={execution.estimated ? HINT_TEXT.estimated : undefined}
    >
      <strong className="check-card__execution-lots num">{execution.lots}</strong>
      {execution.note ? <p className="check-card__execution-note">{execution.note}</p> : null}
      {execution.prices.length > 0 ? (
        <div className="check-card__metric-pair">
          {execution.prices.map((metric) => (
            <div key={metric.label}>
              <div className="check-card__metric-label">{metric.label}</div>
              <div className="check-card__metric-value num">{metric.value}</div>
            </div>
          ))}
        </div>
      ) : null}
      {execution.remainder.length > 0 ? (
        <div className="check-card__metric-pair">
          {execution.remainder.map((metric) => (
            <div key={metric.label}>
              <div className="check-card__metric-label">{metric.label}</div>
              <div className="check-card__metric-value num">{metric.value}</div>
            </div>
          ))}
        </div>
      ) : null}
    </Section>
  );
}
