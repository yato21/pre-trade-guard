import { useId } from "react";
import type { ReactElement } from "react";

import Badge from "../../ui/Badge";
import type { Flag } from "../../../api/types";
import { FLAG_TITLES, SEVERITY, humanizeKey } from "../../../domain/check";
import { formatFlagValue } from "../format";

export interface FlagsSectionProps {
  flags: Flag[];
}

export default function FlagsSection({ flags }: FlagsSectionProps): ReactElement {
  const titleId = useId();

  return (
    <section className="hint-card__section" aria-labelledby={titleId}>
      <h3 className="hint-card__section-title" id={titleId}>
        Проверки
      </h3>
      {flags.length === 0 ? (
        <p className="hint-card__empty">Проверки не вернулись</p>
      ) : (
        <div className="hint-card__flags">
          {flags.map((flag) => {
            const severity = SEVERITY[flag.severity];
            const flagTitleId = `${titleId}-${flag.id}`;
            return (
              <article
                className={`hint-card__flag hint-card__flag--${flag.severity}`}
                key={flag.id}
                aria-labelledby={flagTitleId}
              >
                <div className="hint-card__flag-head">
                  <h4 className="hint-card__flag-title" id={flagTitleId}>
                    {FLAG_TITLES[flag.id]}
                  </h4>
                  <span className={`hint-card__severity hint-card__severity--${flag.severity}`}>
                    <span className="hint-card__severity-icon" aria-hidden="true">
                      {severity.icon}
                    </span>
                    <span>{severity.label}</span>
                  </span>
                  {flag.estimated ? <Badge>оценка</Badge> : null}
                </div>
                {flag.message ? <p className="hint-card__flag-message">{flag.message}</p> : null}
                {Object.keys(flag.values).length > 0 ? (
                  <dl className="hint-card__list hint-card__flag-values">
                    {Object.entries(flag.values).map(([name, value]) => (
                      <div className="hint-card__row" key={name}>
                        <dt>{humanizeKey(name)}</dt>
                        <dd>
                          <span className="hint-card__value num">{formatFlagValue(name, value)}</span>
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
    </section>
  );
}
