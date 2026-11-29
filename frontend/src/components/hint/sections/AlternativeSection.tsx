import { useId } from "react";
import type { ReactElement } from "react";

import { Button } from "../../ui";
import type { Alternative } from "../../../api/types";
import { formatLots } from "../../../lib/format";
import { formatNumber } from "../format";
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
            <MetricRow label="Ожидаемая стоимость" value={formatNumber(alternative.expectedCostBps)} unit="б.п." />
            <MetricRow
              label="Разница с текущим исполнением"
              value={formatNumber(alternative.deltaVsAsIsBps)}
              unit="б.п."
            />
            <MetricRow
              label="Перед тобой в очереди"
              value={formatLots(alternative.queueAheadLots)}
            />
            <MetricRow label="До цены рынку пройти" value={formatLots(alternative.volumeToPriceLots)} />
          </dl>
          <p className="check-card__note">
            Объёмы — из стакана на момент проверки: это снимок, а не обещание исполнения.
            {alternative.depthTruncated
              ? " Видны не все уровни: объём на пути может быть больше."
              : ""}
          </p>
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
