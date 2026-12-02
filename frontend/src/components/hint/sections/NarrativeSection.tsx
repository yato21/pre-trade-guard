import { type ReactElement } from "react";

import { type NarrativeResponse } from "@/api/types";
import { buildNarrativeView } from "../hint-view";
import ModelTextSection from "./ModelTextSection";

interface NarrativeSectionProps {
  narrative: NarrativeResponse | null;
  loading: boolean;
}

export default function NarrativeSection({ narrative, loading }: NarrativeSectionProps): ReactElement {
  const view = buildNarrativeView(narrative, loading);
  return <ModelTextSection view={view} />;
}
