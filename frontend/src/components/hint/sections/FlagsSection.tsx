import { type ReactElement, useId } from "react";

import { type Flag } from "@/api/types";
import { FLAG_TITLES, SEVERITY, humanizeKey } from "@/domain/check";
import { formatFlagValue } from "@/lib/format";
import { CARD_SECTIONS } from "@/lib/labels";
import Badge from "@/components/ui/Badge";
import Section from "./Section";

interface FlagsSectionProps {
  flags: Flag[];
}

export default function FlagsSection({ flags }: FlagsSectionProps): ReactElement {
  // Заголовки флагов ссылаются на id заголовка секции, поэтому он нужен снаружи.
  const titleId = useId();

  return (
    <Section title={CARD_SECTIONS.flags} id={titleId}>
      {flags.length === 0 ? (
        <p className="check-card__empty">Проверки не вернулись</p>
      ) : (
        <div className="check-card__flags">
          {flags.map((flag) => {
            const severity = SEVERITY[flag.severity];
            const flagTitleId = `${titleId}-${flag.id}`;
            return (
              <article
                className={`check-card__flag check-card__flag--${flag.severity}`}
                key={flag.id}
                aria-labelledby={flagTitleId}
              >
                <div className="check-card__flag-head">
                  <h4 className="check-card__flag-title" id={flagTitleId}>
                    {FLAG_TITLES[flag.id]}
                  </h4>
                  <span className={`check-card__severity check-card__severity--${flag.severity}`}>
                    <span className="check-card__severity-icon" aria-hidden="true">
                      {severity.icon}
                    </span>
                    <span>{severity.label}</span>
                  </span>
                  {flag.estimated ? <Badge>оценка</Badge> : null}
                </div>
                {flag.message ? <p className="check-card__flag-message">{flag.message}</p> : null}
                {Object.keys(flag.values).length > 0 ? (
                  <dl className="check-card__list check-card__flag-values">
                    {Object.entries(flag.values).map(([name, value]) => (
                      <div className="check-card__row" key={name}>
                        <dt>{humanizeKey(name)}</dt>
                        <dd>
                          <span className="check-card__value num">{formatFlagValue(name, value)}</span>
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </Section>
  );
}
