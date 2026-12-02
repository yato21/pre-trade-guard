import { type ReactElement } from "react";

import { STATUS_LABELS } from "@/lib/labels";
import { type RiskRowView } from "../hint-view";

interface RiskRowProps {
  row: RiskRowView;
}

export default function RiskRow({ row }: RiskRowProps): ReactElement {
  // Важность строки дублируется словом: цвет — не единственный носитель смысла.
  const severity = row.tone && row.tone !== "ok"
    ? <span className="sr-only">{STATUS_LABELS[row.tone]}. </span>
    : null;
  return (
    <div className="check-card__risk-row">
      <span className="check-card__risk-name">{severity}{row.label}</span>
      <strong className="check-card__risk-value num">{row.value}</strong>
      {row.detail ? (
        <span className={`check-card__risk-detail${row.tone ? ` check-card__risk-detail--${row.tone}` : ""}`}>
          {row.detail}
        </span>
      ) : null}
    </div>
  );
}
