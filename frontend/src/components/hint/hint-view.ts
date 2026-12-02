import {
  type AnomalyRecord,
  type CheckResponse,
  type Flag,
  type InvestigationResponse,
  type NarrativeResponse,
} from "@/api/types";
import {
  bps,
  currencyUnit,
  formatLots,
  formatPercentValue,
  formatShortDate,
  formatSnapshot,
  formatTime,
  money,
  pluralRu,
  priceWithCurrency,
} from "@/lib/format";
import {
  CARD_SECTIONS,
  DIRECTION_LABELS,
  HINT_TEXT,
  INVESTIGATION_DEGRADED_NOTE,
  NARRATIVE_DEGRADED_NOTE,
  TOOL_LABELS,
} from "@/lib/labels";

export type CardTone = "ok" | "info" | "warning" | "critical";

export interface StatusView {
  tone: CardTone;
  label?: string;
}

export interface MetricView {
  label: string;
  value: string;
}

export interface RiskRowView extends MetricView {
  id: string;
  detail?: string;
  tone?: CardTone;
}

export interface HintView {
  header: {
    ticker: string;
    orderEcho: string;
    snapshotAt: string;
    snapshotText: string;
  };
  costs: {
    totalRub: string;
    totalBps: string;
    orderValue?: string;
    orderValueEstimated: boolean;
    status?: StatusView;
  };
  execution: {
    lots: string;
    note?: string;
    estimated: boolean;
    status: StatusView;
    prices: MetricView[];
    remainder: MetricView[];
  };
  risks: {
    status: StatusView;
    rows: RiskRowView[];
  };
  alternative: {
    rawPrice: string;
    price: string;
    queue: string;
    horizon: string;
    estimated: boolean;
    details: string[];
  } | null;
  priceUnit: string;
}

export interface ModelTextView {
  title: string;
  text: string;
  note?: string;
  evidence?: string;
  tone?: CardTone;
}

const toneRank: Record<CardTone, number> = { ok: 0, info: 1, warning: 2, critical: 3 };

function worstTone(tones: CardTone[]): CardTone {
  return tones.reduce<CardTone>((result, tone) => toneRank[tone] > toneRank[result] ? tone : result, "ok");
}

function asNumber(raw: unknown): number | null {
  if (typeof raw === "number") {
    return Number.isFinite(raw) ? raw : null;
  }
  if (typeof raw === "string" && raw.trim() !== "") {
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function flagValue(flag: Flag | undefined, name: string): number | null {
  return asNumber(flag?.values[name]);
}

function findFlag(check: CheckResponse, id: Flag["id"]): Flag | undefined {
  return check.flags.find((flag) => flag.id === id);
}

function estimateNote(estimated: boolean): string[] {
  return estimated ? [HINT_TEXT.estimated] : [];
}

function buildMarginRow(margin: Flag | undefined, priceUnit: string): RiskRowView {
  if (!margin) {
    return {
      id: "margin",
      label: HINT_TEXT.margin,
      value: HINT_TEXT.notChecked,
      detail: HINT_TEXT.noData,
      tone: "warning",
    };
  }

  const levelAfter = flagValue(margin, "levelAfter");
  const sufficiency = flagValue(margin, "sufficiency");
  const marginRub = flagValue(margin, "marginRub");
  const distance = flagValue(margin, "distanceToCallRub");
  const missingFunds = flagValue(margin, "missingFundsRub");
  const thresholdNotSet = flagValue(margin, "thresholdNotSet") !== null;
  const coverageMissing = sufficiency === null;
  const coverageReason = flagValue(margin, "noRate") !== null ? HINT_TEXT.marginNoRate : HINT_TEXT.marginNoStarting;
  const notes = estimateNote(margin.estimated || flagValue(margin, "levelEstimated") === 1);

  let value: string = HINT_TEXT.notCalculated;
  let detail: string = coverageMissing ? coverageReason : HINT_TEXT.marginDistanceMissing;
  let tone: CardTone = "warning";

  if (missingFunds !== null && missingFunds > 0) {
    value = HINT_TEXT.marginCall;
    detail = `Требуется внести ${money(missingFunds, priceUnit)} ${HINT_TEXT.marginFromBroker}`;
    if (thresholdNotSet) notes.push(HINT_TEXT.marginUnset);
    tone = "critical";
  } else if (thresholdNotSet) {
    value = HINT_TEXT.marginUnset;
    if (!coverageMissing) {
      detail = HINT_TEXT.marginThresholdMissing;
    }
    if (distance !== null) notes.unshift(`До требования ${money(distance, priceUnit)}`);
    if (marginRub !== null) {
      notes.unshift(`ГО по заявке ${money(marginRub, priceUnit)}`);
    }
  } else if (distance !== null) {
    const call = distance <= 0 || (levelAfter !== null && levelAfter <= 0);
    const near = !call && (margin.severity !== "ok" || (levelAfter !== null && levelAfter < 1));
    value = call ? HINT_TEXT.marginCall : near ? HINT_TEXT.marginNear : HINT_TEXT.marginSafe;
    detail = `До требования ${money(distance, priceUnit)}`;
    // Тон строки повторяет серверную важность: требование — критично, предупреждение — жёлтое,
    // внимание — нейтральное; сам интерфейс важность не повышает.
    tone = call ? "critical" : margin.severity === "warning" ? "warning" : near ? "info" : "ok";
  }

  if (coverageMissing && distance !== null && !thresholdNotSet && !(missingFunds !== null && missingFunds > 0)) {
    notes.unshift(`Покрытие не рассчитано: ${coverageReason}`);
    detail = `До требования ${money(distance, priceUnit)}`;
  }

  return {
    id: "margin",
    label: HINT_TEXT.margin,
    value,
    detail: [detail, ...notes].filter(Boolean).join(" · "),
    tone: tone === "ok" ? undefined : tone,
  };
}

function anomalyTone(anomaly: AnomalyRecord): CardTone | undefined {
  return anomaly.severity === "warning" || anomaly.severity === "critical" ? anomaly.severity : undefined;
}

function daysAhead(days: number): string {
  return days === 0
    ? HINT_TEXT.today
    : `через ${days} ${pluralRu(days, ["день", "дня", "дней"])}`;
}

function buildRisks(check: CheckResponse, priceUnit: string): HintView["risks"] {
  const concentration = findFlag(check, "concentration");
  const margin = findFlag(check, "margin");
  const eligibility = findFlag(check, "eligibility");
  const costs = findFlag(check, "costs");
  const anomalies = check.anomalies;
  const concentrationAnomaly = anomalies.find((anomaly) => anomaly.kind === "concentration");
  const eventAnomalies = anomalies.filter((anomaly) => anomaly.kind === "near_event");
  const dividends = check.dividends;
  const dividend = dividends?.checked === true ? dividends.nearest : null;
  const dividendEvent = dividend && eventAnomalies.length > 0 ? eventAnomalies[0] : null;
  const rows: RiskRowView[] = [];

  if (check.flags.length === 0) {
    rows.push({
      id: "checks-missing",
      label: HINT_TEXT.checksMissing,
      value: HINT_TEXT.checksMissingValue,
      detail: HINT_TEXT.noData,
      tone: "warning",
    });
  }

  const share = flagValue(concentration, "shareAfter");
  const sector = flagValue(concentration, "sectorAfter");
  const shareThreshold = concentrationAnomaly?.threshold
    ?? (concentration && concentration.severity !== "ok" ? check.thresholds?.shareWarning : null);
  const sectorThreshold = concentration && concentration.severity !== "ok" ? check.thresholds?.sectorWarning : null;
  if (concentration) {
    rows.push({
      id: "share",
      label: `Доля ${check.instrument.ticker}`,
      value:
        share === null
          ? HINT_TEXT.notChecked
          : share > 100
            ? HINT_TEXT.shareOverPortfolio
            : formatPercentValue(share),
      detail: share === null
        ? HINT_TEXT.noData
        : [
            share > 105 ? HINT_TEXT.shareTimes(share / 100) : share > 100 ? HINT_TEXT.shareOverHundred : "",
            shareThreshold !== null && shareThreshold !== undefined ? `порог ${formatPercentValue(shareThreshold)}` : "",
            concentration.estimated ? HINT_TEXT.estimated : "",
          ].filter(Boolean).join(" · "),
      tone: share === null ? "warning" : concentrationAnomaly ? anomalyTone(concentrationAnomaly) : undefined,
    });
    if (sector === null) {
      rows.push({ id: "sector", label: HINT_TEXT.sectorShare, value: HINT_TEXT.notChecked, detail: HINT_TEXT.noData, tone: "warning" });
    } else if (concentration.severity !== "ok") {
      rows.push({
        id: "sector",
        label: HINT_TEXT.sectorShare,
        value: sector > 100 ? HINT_TEXT.shareOverPortfolio : formatPercentValue(sector),
        detail: [
          sector > 105 ? HINT_TEXT.shareTimes(sector / 100) : sector > 100 ? HINT_TEXT.shareOverHundred : "",
          sectorThreshold !== null && sectorThreshold !== undefined ? `порог ${formatPercentValue(sectorThreshold)}` : "",
          concentration.estimated ? HINT_TEXT.estimated : "",
        ].filter(Boolean).join(" · ") || undefined,
      });
    }
  } else if (check.flags.length > 0) {
    rows.push({ id: "share", label: `Доля ${check.instrument.ticker}`, value: HINT_TEXT.notChecked, detail: HINT_TEXT.noData, tone: "warning" });
  }

  const marginRow = buildMarginRow(margin, priceUnit);
  rows.push(marginRow);

  if (eligibility && eligibility.severity !== "ok") {
    const restricted = ["statusNormal", "orderTypeAvailable", "apiTradingAvailable"]
      .some((name) => flagValue(eligibility, name) === 0);
    rows.push({
      id: "eligibility",
      label: HINT_TEXT.eligibility,
      value: restricted ? HINT_TEXT.eligibilityRestricted : HINT_TEXT.notChecked,
      detail: eligibility.estimated ? HINT_TEXT.eligibilityPartial : undefined,
      tone: restricted ? "critical" : "warning",
    });
  } else if (!eligibility && check.flags.length > 0) {
    rows.push({ id: "eligibility", label: HINT_TEXT.eligibility, value: HINT_TEXT.notChecked, detail: HINT_TEXT.noData, tone: "warning" });
  }

  for (const anomaly of anomalies) {
    if (anomaly.kind === "spread_skew") {
      rows.push({
        id: `anomaly-${anomaly.kind}`,
        label: HINT_TEXT.spread,
        value: bps(anomaly.actual),
        detail: `порог ${bps(anomaly.threshold)}`,
        tone: anomalyTone(anomaly),
      });
    } else if (anomaly.kind === "price_move") {
      rows.push({
        id: `anomaly-${anomaly.kind}`,
        label: HINT_TEXT.priceMove,
        value: bps(anomaly.actual),
        detail: `${anomaly.window} · порог по модулю ${bps(anomaly.threshold)}`,
        tone: anomalyTone(anomaly),
      });
    } else if (anomaly.kind === "near_event" && !dividend) {
      rows.push({
        id: `anomaly-${anomaly.kind}`,
        label: HINT_TEXT.event,
        value: daysAhead(anomaly.actual),
        detail: anomaly.window,
        tone: anomalyTone(anomaly),
      });
    }
  }

  const eventDays = flagValue(costs, "eventDays");
  if (eventDays !== null && eventAnomalies.length === 0 && !dividend) {
    rows.push({ id: "event", label: HINT_TEXT.event, value: daysAhead(eventDays), tone: "warning" });
  }

  if (dividend) {
    const amount = asNumber(dividend.amountPerShare);
    const yieldPercent = asNumber(dividend.yieldPercent);
    const days = dividendEvent?.actual ?? (eventAnomalies.length === 0 ? eventDays : null);
    const detail = [
      days !== null && days !== undefined ? daysAhead(days) : "",
      dividend.lastBuyDate ? `покупка до ${formatShortDate(dividend.lastBuyDate)}` : "",
      dividend.recordDate ? `отсечка ${formatShortDate(dividend.recordDate)}` : "",
      dividend.paymentDate ? `выплата ${formatShortDate(dividend.paymentDate)}` : "",
      yieldPercent !== null ? `доходность ${formatPercentValue(yieldPercent)}` : "",
      dividend.estimated ? HINT_TEXT.estimated : "",
    ].filter(Boolean).join(" · ");
    rows.push({
      id: "dividend",
      label: HINT_TEXT.dividendPerShare,
      value: amount === null ? HINT_TEXT.dividendNotCalculated : money(amount, currencyUnit(dividend.currency ?? priceUnit)),
      detail,
      tone: dividendEvent ? anomalyTone(dividendEvent) : undefined,
    });
  }

  if (dividends?.checked !== true) {
    rows.push({ id: "dividends", label: HINT_TEXT.dividends, value: HINT_TEXT.notChecked, detail: HINT_TEXT.noData, tone: "warning" });
  }

  const marginGap = flagValue(margin, "sufficiency") === null && flagValue(margin, "levelAfter") === null;
  const hasDataGap = share === null || sector === null || marginGap || dividends?.checked !== true
    || Boolean(dividend?.estimated) || Boolean(eligibility && eligibility.severity !== "ok" && eligibility.estimated)
    || check.flags.length === 0;
  const tones: CardTone[] = [margin?.severity ?? "warning"];
  // Требование о внесении — факт сильнее серверного severity, которое может остаться спокойным
  // при неполном ответе. Неизвестный порог, наоборот, не повышаем до предупреждения.
  if (marginRow.tone === "critical") tones.push("critical");
  if (concentration) tones.push(concentration.severity);
  if (eligibility) tones.push(eligibility.severity);
  tones.push(...anomalies.map((anomaly) => anomaly.severity));
  if (eventDays !== null && eventAnomalies.length === 0 && costs) tones.push(costs.severity);
  let status = worstTone(tones);
  if (hasDataGap && status === "ok") status = "info";
  return { status: { tone: status }, rows };
}

function buildExecution(check: CheckResponse, priceUnit: string): HintView["execution"] {
  const execution = check.execution.asIs;
  const filled = execution.filledLots;
  const quantity = check.order.quantity;
  const isLimit = check.order.orderType === "limit";
  // Судьбу заявки и остаток считает сервер (C-032): интерфейс их только показывает и никогда
  // не выводит сам — отсутствие статуса честнее догадки по числу лотов.
  const machineStatus = execution.status ?? null;
  const remainingLots = execution.remainingLots ?? null;
  const impactKnown = !isLimit && machineStatus === "partial" && execution.estimated
    && (execution.impactExtraBps > 0 || Boolean(execution.impactExtraRangeBps));
  const note = machineStatus === null
    ? HINT_TEXT.executionUnknownNote
    : machineStatus === "full"
      ? undefined
      : machineStatus === "queued"
        ? HINT_TEXT.executionQueuedNote
        : isLimit && remainingLots !== null
          ? `${formatLots(remainingLots)} останется в заявке`
          : impactKnown ? HINT_TEXT.executionEstimatedRemainder : HINT_TEXT.executionUnknownRemainder;
  const status: StatusView = machineStatus === null
    ? { tone: "info", label: HINT_TEXT.executionUnknown }
    : machineStatus === "full"
      ? { tone: "ok", label: HINT_TEXT.executionFull }
      : machineStatus === "partial"
          ? isLimit
            ? { tone: "info", label: HINT_TEXT.executionPartial }
            : { tone: "info", label: impactKnown ? HINT_TEXT.estimated : HINT_TEXT.executionNoEstimate }
          : { tone: "warning", label: HINT_TEXT.executionQueued };
  const prices = filled > 0
    ? [
        { label: HINT_TEXT.averagePrice, value: priceWithCurrency(execution.vwap, priceUnit) },
        { label: HINT_TEXT.worstPrice, value: priceWithCurrency(execution.worstPrice, priceUnit) },
      ]
    : check.order.price !== null && check.order.price !== undefined
      ? [{ label: HINT_TEXT.limitPrice, value: priceWithCurrency(check.order.price, priceUnit) }]
      : [];
  const remainder: MetricView[] = [];
  if (impactKnown) {
    remainder.push({ label: HINT_TEXT.remainderCost, value: bps(execution.impactExtraBps) });
    if (execution.impactExtraRangeBps) {
      remainder.push({
        label: HINT_TEXT.estimateRange,
        value: `${execution.impactExtraRangeBps[0]}–${execution.impactExtraRangeBps[1]} б.п.`,
      });
    }
  }
  return {
    lots: `${formatLots(filled)} из ${formatLots(quantity)}`,
    note,
    estimated: execution.estimated,
    status,
    prices,
    remainder,
  };
}

function costStatus(costs: Flag | undefined, slippage: Flag | undefined): StatusView {
  const tone = worstTone([costs?.severity ?? "ok", slippage?.severity ?? "ok"]);
  return { tone, label: tone === "warning" ? HINT_TEXT.costsHigh : undefined };
}


export function buildHintView(check: CheckResponse): HintView {
  const priceUnit = currencyUnit(check.instrument.priceCurrency);
  const costs = findFlag(check, "costs");
  const slippage = findFlag(check, "slippage");
  const orderType = check.order.orderType;
  const typeEcho = orderType === "limit" && check.order.price !== null && check.order.price !== undefined
    ? `лимит ${priceWithCurrency(check.order.price, priceUnit)}`
    : orderType === "market" ? "рыночная" : "лучшая цена";
  const alternative = check.alternative;

  return {
    header: {
      ticker: check.instrument.ticker,
      orderEcho: `${DIRECTION_LABELS[check.order.direction]} · ${formatLots(check.order.quantity)} · ${typeEcho}`,
      snapshotAt: check.snapshotAt,
      snapshotText: formatSnapshot(check.snapshotAt),
    },
    costs: {
      totalRub: money(check.execution.is.totalRub, priceUnit),
      totalBps: bps(check.execution.is.totalBps),
      orderValue: check.execution.orderValueRub ? money(check.execution.orderValueRub, priceUnit) : undefined,
      orderValueEstimated: check.execution.orderValueEstimated === true,
      // Статус издержек отвечает за издержки: близкое событие живёт отдельной строкой риска
      // и не вправе лишать секцию её собственного статуса (решение C-033).
      status: costs || slippage
        ? costStatus(costs, slippage)
        : { tone: "info", label: HINT_TEXT.costNoData },
    },
    execution: buildExecution(check, priceUnit),
    risks: buildRisks(check, priceUnit),
    alternative: alternative
      ? {
          rawPrice: alternative.price,
          price: priceWithCurrency(alternative.price, priceUnit),
          queue: formatLots(alternative.queueAheadLots),
          horizon: `горизонт ${alternative.horizonMinutes} ${pluralRu(alternative.horizonMinutes, ["минута", "минуты", "минут"])}`,
          estimated: alternative.estimated,
          details: [
            alternative.volumeToPriceLots > 0 ? `до цены ${formatLots(alternative.volumeToPriceLots)}` : "",
            alternative.depthTruncated ? HINT_TEXT.alternativeDepth : "",
          ].filter(Boolean),
        }
      : null,
    priceUnit,
  };
}

export function buildNarrativeView(narrative: NarrativeResponse | null, loading: boolean): ModelTextView {
  const text = narrative?.text.trim() ?? "";
  let note: string | undefined;
  if (loading && !text) note = HINT_TEXT.narrativeWaiting;
  else if (narrative?.degraded && !loading) note = NARRATIVE_DEGRADED_NOTE(narrative.reason);
  else if (!text) note = HINT_TEXT.narrativeMissing;
  return { title: CARD_SECTIONS.narrative, text, note };
}

function evidenceLine(investigation: InvestigationResponse | null): string | undefined {
  if (!investigation) return undefined;
  const points: { label: string; time: string }[] = [];
  const seen = new Set<string>();
  for (const fact of investigation.facts) {
    const source = investigation.sources.find((item) => item.tool === fact.tool && item.at === fact.at);
    const label = TOOL_LABELS[fact.tool] ?? "данные";
    const key = `${label}|${fact.at}`;
    if (seen.has(key)) continue;
    seen.add(key);
    points.push({ label, time: source?.error ? "недоступно" : formatTime(fact.at) });
  }
  for (const source of investigation.sources) {
    if (!source.error) continue;
    const label = TOOL_LABELS[source.tool] ?? "данные";
    if (!points.some((point) => point.label === label)) points.push({ label, time: "недоступно" });
  }
  if (points.length === 0) return undefined;
  const times = new Set(points.map((point) => point.time));
  if (times.size === 1 && points[0].time) {
    return points.map((point) => point.label).join(", ") + ` — ${points[0].time}`;
  }
  return points.map((point) => `${point.label}${point.time ? ` ${point.time}` : ""}`).join(" · ");
}

export function buildInvestigationView(
  anomalies: AnomalyRecord[],
  investigation: InvestigationResponse | null,
  loading: boolean,
): ModelTextView {
  const text = investigation?.text.trim() ?? "";
  const hasContent = Boolean(text) || Boolean(investigation?.facts.length);
  let note: string | undefined;
  if (loading && !text) note = HINT_TEXT.investigationWaiting;
  else if (!investigation) note = HINT_TEXT.investigationPending;
  else if (investigation.degraded && !hasContent) note = HINT_TEXT.investigationFailed;
  else if (investigation.degraded) note = INVESTIGATION_DEGRADED_NOTE(investigation.reason);
  else if (!text) note = HINT_TEXT.investigationEmpty;
  return {
    title: CARD_SECTIONS.investigation,
    text,
    note,
    evidence: evidenceLine(investigation),
    tone: worstTone(anomalies.map((anomaly) => anomaly.severity)),
  };
}
