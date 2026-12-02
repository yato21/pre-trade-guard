import { type ReactElement } from "react";

import { CARD_SECTIONS, HINT_TEXT } from "@/lib/labels";
import Button from "@/components/ui/Button";
import { type HintView } from "../hint-view";
import Section from "./Section";

interface AlternativeSectionProps {
  alternative: HintView["alternative"];
  applying: boolean;
  onApply?: (price: string) => void;
}

export default function AlternativeSection({ alternative, applying, onApply }: AlternativeSectionProps): ReactElement {
  const details = alternative?.details.join(" · ") ?? "";
  return (
    <Section
      title={CARD_SECTIONS.alternative}
      meta={alternative ? (
        <>
          <span className="num">{alternative.horizon}</span>
          {alternative.estimated ? <span>{HINT_TEXT.estimated}</span> : null}
        </>
      ) : undefined}
    >
      {alternative ? (
        <div className="check-card__alternative">
          <div className="check-card__metric-pair check-card__alternative-grid">
            <div>
              <div className="check-card__metric-label">{HINT_TEXT.alternativePrice}</div>
              <div className="check-card__alternative-price num">{alternative.price}</div>
            </div>
            <div>
              <div className="check-card__metric-label">{HINT_TEXT.alternativeQueue}</div>
              <div className="check-card__alternative-price num">{alternative.queue}</div>
            </div>
          </div>
          {details ? <p className="check-card__alternative-details num">{details}</p> : null}
          <Button disabled={applying} onClick={() => onApply?.(alternative.rawPrice)}>
            {HINT_TEXT.alternativeApply}
          </Button>
        </div>
      ) : (
        <p className="check-card__empty">{HINT_TEXT.alternativeEmpty}</p>
      )}
    </Section>
  );
}
