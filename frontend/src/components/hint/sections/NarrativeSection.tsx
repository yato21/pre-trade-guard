import { useId } from "react";
import type { ReactElement } from "react";

import type { NarrativeResponse } from "../../../api/types";

export interface NarrativeSectionProps {
  narrative: NarrativeResponse | null;
  loading: boolean;
}

export default function NarrativeSection({
  narrative,
  loading,
}: NarrativeSectionProps): ReactElement | null {
  const titleId = useId();

  if (!narrative && !loading) {
    return null;
  }

  return (
    <section className="hint-card__section" aria-labelledby={titleId}>
      <h3 className="hint-card__section-title" id={titleId}>
        Что это значит
      </h3>
      {loading ? (
        <p className="hint-card__note">Текст готовится…</p>
      ) : (
        <>
          <p className="hint-card__narrative">{narrative?.text}</p>
          {narrative?.degraded ? (
            <p className="hint-card__note">
              Текст собран без модели: числа и оценки выше посчитаны кодом.
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}
