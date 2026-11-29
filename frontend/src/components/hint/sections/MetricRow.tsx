import type { ReactElement } from "react";

export interface MetricRowProps {
  label: string;
  value: string;
  unit?: string;
}

export default function MetricRow({ label, value, unit }: MetricRowProps): ReactElement {
  return (
    <div className="check-card__row">
      <dt>{label}</dt>
      <dd>
        <span className="check-card__value num">{value}</span>
        {unit ? (
          <>
            {" "}
            <span className="check-card__unit">{unit}</span>
          </>
        ) : null}
      </dd>
    </div>
  );
}
