import { useId } from "react";
import type { ReactElement } from "react";

import Button from "../../ui/Button";
import type { Alternative } from "../../../api/types";
import { formatNumber, formatProbability } from "../format";
import MetricRow from "./MetricRow";

export interface AlternativeSectionProps {
  alternative: Alternative | null | undefined;
  priceUnit: string;
  applying: boolean;
  onApply?: (price: string) => void;
}

export default function AlternativeSection({
  alternative,
  priceUnit,
  applying,
  onApply,
}: AlternativeSectionProps): ReactElement {
  const titleId = useId();

  return (
    <section className="check-card__section" aria-labelledby={titleId}>
      <h3 className="check-card__section-title" id={titleId}>
        Альтернатива
      </h3>
      {alternative ? (
        <div className="check-card__alternative">
          <dl className="check-card__list">
            <MetricRow label="Цена" value={alternative.price} unit={priceUnit} />
            <MetricRow label="Вероятность исполнения" value={formatProbability(alternative.expectedFillProbability)} />
            <MetricRow label="Ожидаемая стоимость" value={formatNumber(alternative.expectedCostBps)} unit="б.п." />
            <MetricRow
              label="Разница с текущим исполнением"
              value={formatNumber(alternative.deltaVsAsIsBps)}
              unit="б.п."
            />
          </dl>
          <Button small disabled={applying} onClick={() => onApply?.(alternative.price)}>
            Применить
          </Button>
        </div>
      ) : (
        <p className="check-card__empty">Альтернатива не построена</p>
      )}
    </section>
  );
}
