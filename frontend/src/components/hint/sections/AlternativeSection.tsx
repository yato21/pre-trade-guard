import { type ReactElement } from "react";

import { type Alternative } from "@/api/types";
import { formatLots, formatNumber } from "@/lib/format";
import { CARD_SECTIONS } from "@/lib/labels";
import Button from "@/components/ui/Button";
import MetricRow from "./MetricRow";
import Section from "./Section";

interface AlternativeSectionProps {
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
  return (
    <Section title={CARD_SECTIONS.alternative}>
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
    </Section>
  );
}
