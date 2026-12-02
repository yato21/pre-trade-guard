import { type ReactElement, type ReactNode, useId } from "react";

import { type StatusView } from "../hint-view";
import StatusBadge from "./StatusBadge";

interface SectionProps {
  title: string;
  children: ReactNode;
  status?: StatusView;
  meta?: ReactNode;
}

export default function Section({ title, children, status, meta }: SectionProps): ReactElement {
  const titleId = useId();
  return (
    <section className="check-card__section" aria-labelledby={titleId}>
      <div className="check-card__section-head">
        <h3 className="check-card__section-title" id={titleId}>{title}</h3>
        <div className="check-card__section-flags">
          {meta ? <span className="check-card__section-meta">{meta}</span> : null}
          {status ? <StatusBadge tone={status.tone} label={status.label} /> : null}
        </div>
      </div>
      {children}
    </section>
  );
}
