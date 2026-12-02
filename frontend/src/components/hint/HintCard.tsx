import { type ReactElement, useId, useMemo } from "react";

import { type CheckResponse, type InvestigationResponse, type NarrativeResponse } from "@/api/types";
import "./HintCard.css";
import { buildHintView } from "./hint-view";
import AlternativeSection from "./sections/AlternativeSection";
import CostSection from "./sections/CostSection";
import ExecutionSection from "./sections/ExecutionSection";
import Header from "./sections/Header";
import InvestigationSection from "./sections/InvestigationSection";
import NarrativeSection from "./sections/NarrativeSection";
import RisksSection from "./sections/RisksSection";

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
  const view = useMemo(() => check ? buildHintView(check) : null, [check]);

  if (blocked !== null) {
    return (
      <section className="check-card" aria-labelledby={titleId}>
        <h2 className="check-card__title" id={titleId}>{blocked.title}</h2>
        <p className="check-card__blocked-text">{blocked.message}</p>
        <button type="button" className="check-card__blocked-action" onClick={blocked.onRetry}>
          {blocked.actionLabel}
        </button>
      </section>
    );
  }

  if (!view || check === null) return null;

  return (
    <section className="check-card" aria-labelledby={titleId}>
      <Header header={view.header} titleId={titleId} />
      <CostSection costs={view.costs} />
      <ExecutionSection execution={view.execution} />
      <RisksSection risks={view.risks} />
      <AlternativeSection
        alternative={view.alternative}
        applying={applying}
        onApply={onApplyAlternative}
      />
      <div className="check-card__explanations">
        <NarrativeSection narrative={narrative} loading={narrativeLoading} />
        <InvestigationSection
          anomalies={check.anomalies}
          investigation={investigation}
          loading={investigationLoading}
        />
      </div>
      {journalError ? <p className="check-card__journal">{journalError}</p> : null}
    </section>
  );
}
