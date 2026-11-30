import { type ReactElement } from "react";

import { type AnomalyRecord, type InvestigationResponse } from "@/api/types";
import { formatTime } from "@/lib/format";
import { CARD_SECTIONS } from "@/lib/labels";
import Section from "./Section";

interface InvestigationSectionProps {
  anomalies: AnomalyRecord[];
  investigation: InvestigationResponse | null;
  loading: boolean;
}

export default function InvestigationSection({
  anomalies,
  investigation,
  loading,
}: InvestigationSectionProps): ReactElement | null {
  if (anomalies.length === 0) {
    return null;
  }

  const finished = !loading && investigation !== null;
  const failed = finished && investigation.degraded;

  return (
    <Section title={CARD_SECTIONS.investigation}>
      <ul className="check-card__anomalies">
        {anomalies.map((anomaly) => (
          <li key={anomaly.kind} className={`check-card__anomaly--${anomaly.severity}`}>
            {anomaly.message}
          </li>
        ))}
      </ul>
      {loading ? <p className="check-card__note">Расследование идёт...</p> : null}
      {finished && investigation.text ? (
        <p className="check-card__narrative">{investigation.text}</p>
      ) : null}
      {finished && investigation.facts.length > 0 ? (
        <ul className="check-card__facts">
          {investigation.facts.map((fact, index) => (
            <li key={`${fact.tool}-${index}`}>
              {fact.summary}
              {formatTime(fact.at) ? (
                <span className="check-card__fact-time"> · {formatTime(fact.at)}</span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {failed ? <p className="check-card__note">Расследование не завершено.</p> : null}
    </Section>
  );
}
