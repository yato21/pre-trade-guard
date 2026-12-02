import { type ReactElement } from "react";

import { CARD_SECTIONS, HINT_TEXT } from "@/lib/labels";
import { type HintView } from "../hint-view";
import Section from "./Section";

interface CostSectionProps {
  costs: HintView["costs"];
}

export default function CostSection({ costs }: CostSectionProps): ReactElement {
  return (
    <Section title={CARD_SECTIONS.costs} status={costs.status}>
      <div className="check-card__cost-line">
        <strong className="check-card__cost-value num">{costs.totalRub}</strong>
        <span className="check-card__cost-bps num">{costs.totalBps}</span>
      </div>
      {costs.orderValue ? (
        <p className="check-card__order-value">
          {HINT_TEXT.orderValue} <span className="num">{costs.orderValue}</span>
          {costs.orderValueEstimated ? ` · ${HINT_TEXT.estimated}` : ""}
        </p>
      ) : null}
    </Section>
  );
}
