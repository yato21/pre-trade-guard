import { useId } from "react";
import type { ReactElement } from "react";

import type { AnomalyRecord, InvestigationResponse } from "../../../api/types";

export interface InvestigationSectionProps {
  anomalies: AnomalyRecord[];
  investigation: InvestigationResponse | null;
  loading: boolean;
}

function timeOf(at: string): string {
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return date.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

export default function InvestigationSection({
  anomalies,
  investigation,
  loading,
}: InvestigationSectionProps): ReactElement | null {
  const titleId = useId();

  if (anomalies.length === 0) {
    return null;
  }

  const finished = !loading && investigation !== null;
  const failed = finished && investigation.degraded;

  return (
    <section className="hint-card__section" aria-labelledby={titleId}>
      <h3 className="hint-card__section-title" id={titleId}>
        Что могло повлиять
      </h3>
      <ul className="hint-card__anomalies">
        {anomalies.map((anomaly) => (
          <li key={anomaly.kind} className={`hint-card__anomaly hint-card__anomaly--${anomaly.severity}`}>
            {anomaly.message}
          </li>
        ))}
      </ul>
      {loading ? <p className="hint-card__note">Расследование идёт…</p> : null}
      {finished && investigation.text ? (
        <p className="hint-card__narrative">{investigation.text}</p>
      ) : null}
      {finished && investigation.facts.length > 0 ? (
        <ul className="hint-card__facts">
          {investigation.facts.map((fact, index) => (
            <li key={`${fact.tool}-${index}`} className="hint-card__fact">
              {fact.summary}
              {timeOf(fact.at) ? <span className="hint-card__fact-time"> · {timeOf(fact.at)}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {failed ? <p className="hint-card__note">Расследование не завершено.</p> : null}
    </section>
  );
}
