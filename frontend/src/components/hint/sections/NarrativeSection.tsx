import { type ReactElement } from "react";

import { type NarrativeResponse } from "@/api/types";
import { CARD_SECTIONS } from "@/lib/labels";
import Section from "./Section";

interface NarrativeSectionProps {
  narrative: NarrativeResponse | null;
  loading: boolean;
}

export default function NarrativeSection({
  narrative,
  loading,
}: NarrativeSectionProps): ReactElement | null {
  if (!narrative && !loading) {
    return null;
  }

  return (
    <Section title={CARD_SECTIONS.narrative}>
      {loading ? (
        <p className="check-card__note">Текст готовится...</p>
      ) : (
        <>
          <p className="check-card__narrative">{narrative?.text}</p>
          {narrative?.degraded ? (
            <p className="check-card__note">
              Текст собран без модели: числа и оценки выше посчитаны кодом.
            </p>
          ) : null}
        </>
      )}
    </Section>
  );
}
