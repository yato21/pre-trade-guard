import { type ReactElement, useId } from "react";

import { HINT_TEXT } from "@/lib/labels";
import { type ModelTextView } from "../hint-view";

interface ModelTextSectionProps {
  view: ModelTextView;
}

export default function ModelTextSection({ view }: ModelTextSectionProps): ReactElement {
  const titleId = useId();
  return (
    <section
      className={`check-card__model${view.tone ? ` check-card__model--${view.tone}` : ""}`}
      aria-labelledby={titleId}
    >
      <h3 className="check-card__model-title" id={titleId}>{view.title}</h3>
      {view.text ? <p className="check-card__model-text">{view.text}</p> : null}
      {view.note ? <p className="check-card__model-note">{view.note}</p> : null}
      {view.evidence ? (
        <p className="check-card__model-evidence">{HINT_TEXT.evidence}: {view.evidence}</p>
      ) : null}
    </section>
  );
}
