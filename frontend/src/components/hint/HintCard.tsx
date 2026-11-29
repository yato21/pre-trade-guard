import { type ReactElement, useId } from "react";

import { type CheckResponse, type Flag, type InvestigationResponse, type NarrativeResponse } from "@/api/types";
import { FLAG_ORDER } from "@/domain/check";
import { currencyUnit } from "@/lib/format";
import "./HintCard.css";
import AlternativeSection from "./sections/AlternativeSection";
import DividendsSection from "./sections/DividendsSection";
import ExecutionSection from "./sections/ExecutionSection";
import FlagsSection from "./sections/FlagsSection";
import Header from "./sections/Header";
import InvestigationSection from "./sections/InvestigationSection";
import IsSection from "./sections/IsSection";
import NarrativeSection from "./sections/NarrativeSection";
import WarningsSection from "./sections/WarningsSection";

/** Отказ проверки: причина, текст и единственное действие. */
export interface HintBlockedView {
  title: string;
  message: string;
  actionLabel: string;
  onRetry: () => void;
}

export interface HintCardProps {
  check: CheckResponse | null;
  /** Заполнен, когда проверка не выполнена: числа не показываем вовсе. */
  blocked?: HintBlockedView | null;
  onApplyAlternative?: (price: string) => void;
  applying?: boolean;
  narrative?: NarrativeResponse | null;
  narrativeLoading?: boolean;
  investigation?: InvestigationResponse | null;
  investigationLoading?: boolean;
  journalError?: string | null;
}

export default function HintCard({
  check,
  blocked = null,
  onApplyAlternative,
  applying = false,
  narrative = null,
  narrativeLoading = false,
  investigation = null,
  investigationLoading = false,
  journalError = null,
}: HintCardProps): ReactElement | null {
  const titleId = useId();

  if (blocked !== null) {
    return (
      <section className="check-card" aria-labelledby={titleId}>
        <h2 className="check-card__title" id={titleId}>
          {blocked.title}
        </h2>
        <p className="check-card__blocked-text">{blocked.message}</p>
        <button type="button" className="check-card__blocked-action" onClick={blocked.onRetry}>
          {blocked.actionLabel}
        </button>
      </section>
    );
  }

  if (check === null) {
    return null;
  }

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
      <NarrativeSection narrative={narrative} loading={narrativeLoading} />
      <DividendsSection dividends={check.dividends} />
      <InvestigationSection
        anomalies={check.anomalies}
        investigation={investigation}
        loading={investigationLoading}
      />
      {journalError ? <p className="check-card__note">{journalError}</p> : null}
      <WarningsSection warnings={check.warnings} />
    </section>
  );
}
