import { type ReactElement } from "react";

import { STATUS_LABELS } from "@/lib/labels";
import { type CardTone } from "../hint-view";

interface StatusBadgeProps {
  tone: CardTone;
  label?: string;
}

export default function StatusBadge({ tone, label }: StatusBadgeProps): ReactElement {
  const sign = tone === "ok" ? "✓" : tone === "info" ? "i" : "!";
  return (
    <span className={`check-card__status check-card__status--${tone}`}>
      <span className="check-card__status-sign" aria-hidden="true">{sign}</span>
      <span>{label ?? STATUS_LABELS[tone]}</span>
    </span>
  );
}
