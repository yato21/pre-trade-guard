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
    <section className="check-card__section" aria-labelledby={titleId}>
      <h3 className="check-card__section-title" id={titleId}>
        Что это значит
      </h3>
      {loading ? (
        <p className="check-card__note">Текст готовится…</p>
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
    </section>
  );
}
