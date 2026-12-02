import { type ReactElement } from "react";

import { type AnomalyRecord, type InvestigationResponse } from "@/api/types";
import { buildInvestigationView } from "../hint-view";
import ModelTextSection from "./ModelTextSection";

interface InvestigationSectionProps {
  anomalies: AnomalyRecord[];
  investigation: InvestigationResponse | null;
  loading: boolean;
}

export default function InvestigationSection({
  anomalies,
  investigation,
  loading,
}: InvestigationSectionProps): ReactElement | null {
  if (anomalies.length === 0) return null;
  const view = buildInvestigationView(anomalies, investigation, loading);
  return <ModelTextSection view={view} />;
}
