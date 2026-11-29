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
    <section className="hint-card__section" aria-labelledby={titleId}>
      <h3 className="hint-card__section-title" id={titleId}>
        Предупреждения
      </h3>
      <ul className="hint-card__warnings">
        {warnings.map((warning, index) => (
          <li key={`${index}-${warning}`}>{warning}</li>
        ))}
      </ul>
    </section>
  );
}
