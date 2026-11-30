import { type ReactElement } from "react";

import { CARD_SECTIONS, splitWarnings } from "@/lib/labels";
import Section from "./Section";

interface WarningsSectionProps {
  warnings: string[];
}

export default function WarningsSection({ warnings }: WarningsSectionProps): ReactElement | null {
  const { warnings: real, caveats } = splitWarnings(warnings);
  if (real.length === 0 && caveats.length === 0) {
    return null;
  }

  return (
    <>
      {real.length > 0 ? (
        <Section title={CARD_SECTIONS.warnings}>
          <ul className="check-card__warnings">
            {real.map((warning, index) => (
              <li key={`${index}-${warning}`}>{warning}</li>
            ))}
          </ul>
        </Section>
      ) : null}
      {caveats.length > 0 ? (
        <p className="check-card__note">
          Постоянные оговорки: {caveats.join(" ")}
        </p>
      ) : null}
    </>
  );
}
