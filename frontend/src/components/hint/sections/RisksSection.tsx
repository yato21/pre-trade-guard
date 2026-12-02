import { type ReactElement } from "react";

import { CARD_SECTIONS } from "@/lib/labels";
import { type HintView } from "../hint-view";
import RiskRow from "./RiskRow";
import Section from "./Section";

interface RisksSectionProps {
  risks: HintView["risks"];
}

export default function RisksSection({ risks }: RisksSectionProps): ReactElement {
  return (
    <Section title={CARD_SECTIONS.risks} status={risks.status}>
      <div className="check-card__risk-list">
        {risks.rows.map((row) => <RiskRow key={row.id} row={row} />)}
      </div>
    </Section>
  );
}
