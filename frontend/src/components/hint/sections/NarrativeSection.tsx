import { type ReactElement } from "react";

import { type NarrativeResponse } from "@/api/types";
import { CARD_SECTIONS, NARRATIVE_DEGRADED_NOTE } from "@/lib/labels";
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
      {narrative?.text ? <p className="check-card__narrative">{narrative.text}</p> : null}
      {loading && !narrative?.text ? <p className="check-card__note">Текст готовится...</p> : null}
      {narrative?.degraded && !loading ? (
        <p className="check-card__note">{NARRATIVE_DEGRADED_NOTE(narrative.reason)}</p>
      ) : null}
    </Section>
  );
}
