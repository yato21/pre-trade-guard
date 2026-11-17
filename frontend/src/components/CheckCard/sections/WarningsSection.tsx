import { useId } from "react";
import type { ReactElement } from "react";

export interface WarningsSectionProps {
  warnings: string[];
}

export default function WarningsSection({ warnings }: WarningsSectionProps): ReactElement | null {
  const titleId = useId();

  if (warnings.length === 0) {
    return null;
  }

  return (
    <section className="check-card__section" aria-labelledby={titleId}>
      <h3 className="check-card__section-title" id={titleId}>
        Предупреждения
      </h3>
      <ul className="check-card__warnings">
        {warnings.map((warning, index) => (
          <li key={`${index}-${warning}`}>{warning}</li>
        ))}
      </ul>
    </section>
  );
}
