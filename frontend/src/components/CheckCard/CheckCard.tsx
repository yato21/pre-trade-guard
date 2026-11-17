import { useId } from "react";
import type { ReactElement } from "react";

import type { CheckResponse, Flag } from "../../api/types";
import { FLAG_ORDER } from "../../domain/check";
import { currencyUnit } from "./format";
import Header from "./sections/Header";
import ExecutionSection from "./sections/ExecutionSection";
import IsSection from "./sections/IsSection";
import FlagsSection from "./sections/FlagsSection";
import AlternativeSection from "./sections/AlternativeSection";
import WarningsSection from "./sections/WarningsSection";
import "./CheckCard.css";

export interface CheckCardProps {
  check: CheckResponse;
  onApplyAlternative?: (price: string) => void;
  applying?: boolean;
}

export default function CheckCard({
  check,
  onApplyAlternative,
  applying = false,
}: CheckCardProps): ReactElement {
  const titleId = useId();
  const priceUnit = currencyUnit(check.instrument.priceCurrency);
  const estimated = check.execution.asIs.estimated || Boolean(check.alternative?.estimated);
  const orderedFlags = FLAG_ORDER.map((id) => check.flags.find((flag) => flag.id === id)).filter(
    (flag): flag is Flag => flag !== undefined,
  );

  return (
    <section className="check-card" aria-labelledby={titleId}>
      <Header check={check} titleId={titleId} estimated={estimated} />
      <ExecutionSection execution={check.execution.asIs} priceUnit={priceUnit} />
      <IsSection execution={check.execution.is} priceUnit={priceUnit} />
      <FlagsSection flags={orderedFlags} />
      <AlternativeSection
        alternative={check.alternative}
        priceUnit={priceUnit}
        applying={applying}
        onApply={onApplyAlternative}
      />
      <WarningsSection warnings={check.warnings} />
    </section>
  );
}
