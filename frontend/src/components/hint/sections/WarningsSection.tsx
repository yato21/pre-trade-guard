import { type ReactElement } from "react";

import { CARD_SECTIONS } from "@/lib/labels";
import Section from "./Section";

interface WarningsSectionProps {
  warnings: string[];
}

export default function WarningsSection({ warnings }: WarningsSectionProps): ReactElement | null {
  if (warnings.length === 0) {
    return null;
  }

  return (
    <Section title={CARD_SECTIONS.warnings}>
      <ul className="check-card__warnings">
        {warnings.map((warning, index) => (
          <li key={`${index}-${warning}`}>{warning}</li>
        ))}
      </ul>
    </Section>
  );
}
