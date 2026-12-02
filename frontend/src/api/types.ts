export type Direction = "buy" | "sell";
export type OrderType = "limit" | "market" | "bestprice";
export type Severity = "ok" | "info" | "warning";

export interface SourceRef {
  tool: string;
  at: string;
  cached: boolean;
}

export interface InstrumentRef {
  ticker?: string;
  classCode?: string;
  instrumentUid?: string;
}

export interface CheckRequest {
  accountId: string;
  instrument: InstrumentRef;
  direction: Direction;
  quantity: number;
  orderType: OrderType;
  price?: string;
  depth?: number;
  horizonMinutes?: number;
}

export interface InstrumentInfo {
  ticker: string;
  classCode: string;
  instrumentUid: string;
  lotSize: number;
  tickSize: string;
  priceCurrency: string;
}

export interface BookView {
  bestBid: string;
  bestAsk: string;
  mid: string;
  spreadBps: number;
  bidLevels: number;
  askLevels: number;
  limitUp?: string | null;
  limitDown?: string | null;
  estimated: boolean;
}

export interface AsIsExecution {
  vwap: string;
  slippageBps: number;
  worstPrice: string;
  filledLots: number;
  coverage: number;
  impactExtraBps: number;
  impactExtraRangeBps?: [number, number] | null;
  estimated: boolean;
  // «Не исполнена» в контракте нет: рыночная заявка без объёма завершается ошибкой расчёта,
  // а лимит с остатком встаёт в очередь (C-034 T-001).
  status: "full" | "partial" | "queued";
  remainingLots: number;
}

export interface IsExecution {
  totalBps: number;
  delayBps: number;
  impactBps: number;
  opportunityBps: number;
  feesBps: number;
  timingBps: number;
  totalRub: string;
}

export interface Alternative {
  price: string;
  expectedFillProbability: number;
  /** Объём лотов на цене альтернативы: факт снимка стакана, а не оценка исполнения. */
  queueAheadLots: number;
  /** Объём лотов на пути от лучшей цены до цены альтернативы. */
  volumeToPriceLots: number;
  /** Видны не все уровни: объём до цены может быть больше. */
  depthTruncated: boolean;
  expectedCostBps: number;
  /** При нулевом исполнении сравнение не отдаётся: null (C-034 T-001). */
  deltaVsAsIsBps: number | null;
  horizonMinutes: number;
  gridSize: number;
  estimated: boolean;
}

export interface Flag {
  id: "slippage" | "concentration" | "margin" | "costs" | "eligibility";
  severity: Severity;
  values: Record<string, string | number>;
  message?: string | null;
  sources: SourceRef[];
  estimated: boolean;
}

export interface NarrativeSourceRef extends SourceRef {
  /** Истина, если вызов отклонён каталогом или инструмент вернул ошибку. */
  error?: boolean;
}

export interface NarrativeResponse {
  contractVersion: number;
  requestId: string;
  /** Текст карточки: собран моделью либо шаблоном, если модель недоступна. */
  text: string;
  /** Истина, когда текст собран без модели или отклонён проверкой чисел. */
  degraded: boolean;
  /** Причина деградации: почему текст не от модели. */
  reason?: string | null;
  /** Фактические вызовы инструментов, сделанные по выбору модели. */
  sources: NarrativeSourceRef[];
  /** Время до первого токена: заполняется только при работе модели. */
  ttftMs?: number | null;
  /** Полное время сборки текста. */
  elapsedMs?: number | null;
}

export interface AnomalyRecord {
  kind: "spread_skew" | "price_move" | "near_event" | "concentration";
  severity: "info" | "warning" | "critical";
  message: string;
  actual: number;
  threshold: number;
  window: string;
}

export interface InvestigationFact {
  tool: string;
  at: string;
  arguments: Record<string, unknown>;
  summary: string;
}

export interface InvestigationResponse {
  contractVersion: number;
  requestId: string;
  anomalies: AnomalyRecord[];
  facts: InvestigationFact[];
  /** Пусто, когда расследование не завершено: причина в reason. */
  text: string;
  degraded: boolean;
  reason?: string | null;
  sources: NarrativeSourceRef[];
  ttftMs?: number | null;
  elapsedMs?: number | null;
}

export interface DividendRecord {
  lastBuyDate?: string | null;
  recordDate?: string | null;
  paymentDate?: string | null;
  declaredDate?: string | null;
  amountPerShare?: string | null;
  currency?: string | null;
  yieldPercent?: string | null;
  regularity?: string | null;
  daysToLastBuy?: number | null;
  daysToRecord?: number | null;
  daysToPayment?: number | null;
  estimated?: boolean;
}

export interface DividendFacts {
  /** Ложь, когда данные о дивидендах не получены: показываем «не проверено». */
  checked: boolean;
  nearest?: DividendRecord | null;
}

export interface ThresholdsView {
  shareWarning: number;
  shareInfo: number;
  sectorWarning: number;
  sectorInfo: number;
  marginWarning: number;
  marginInfo: number;
  slippageInfo: number;
  slippageWarning: number;
  costsInfo: number;
  costsWarning: number;
  eventHorizonDays: number;
}

export interface CheckResponse {
  contractVersion: number;
  requestId: string;
  latencyMs: number;
  snapshotAt: string;
  instrument: InstrumentInfo;
  order: { direction: Direction; quantity: number; orderType: OrderType; price?: string | null };
  book: BookView;
  execution: {
    orderValueRub: string;
    orderValueEstimated: boolean;
    asIs: AsIsExecution;
    is: IsExecution;
  };
  alternative?: Alternative | null;
  thresholds: ThresholdsView;
  flags: Flag[];
  sources: SourceRef[];
  warnings: string[];
  anomalies: AnomalyRecord[];
  dividends?: DividendFacts;
}

export interface OrderRequest {
  accountId: string;
  instrument: InstrumentRef;
  direction: Direction;
  quantity: number;
  orderType: OrderType;
  price?: string;
  idempotencyKey: string;
  confirmMarginTrade?: boolean;
}

export interface OrderResponse {
  contractVersion: number;
  orderId: string;
  status: string;
  instrument: { ticker: string; classCode: string; instrumentUid?: string };
  direction: Direction;
  quantity: number;
  orderType: OrderType;
  price?: string | null;
  executedLots?: number | null;
  executedPrice?: string | null;
  commission?: string | null;
  createdAt: string;
  warnings: string[];
}

export interface Account {
  id: string;
  name: string;
  type: string;
  status: string;
}

/** Классы каталога C-024: акции, фонды, облигации (опционы, фьючерсы и валюты не берём). */
export type InstrumentKind = "share" | "etf" | "bond";

/**
 * Строка поиска бумаги. `lotSize` и `currency` приходят из карточки, поэтому у только что
 * найденной бумаги они могут быть null — экран дотягивает их вызовом карточки при выборе.
 */
export interface InstrumentSummary {
  ticker: string;
  classCode: string;
  instrumentUid: string;
  name: string;
  kind: InstrumentKind;
  lotSize: number | null;
  currency: string | null;
  forQualInvestor: boolean;
  weekend: boolean;
}

/** Карточка инструмента: то, что нужно экрану до первой проверки — лот, шаг цены, валюта, статус. */
export interface InstrumentCard {
  ticker: string;
  classCode: string;
  instrumentUid: string;
  name: string;
  kind: InstrumentKind;
  lotSize: number;
  tickSize: string | null;
  currency: string;
  tradingStatus: string | null;
  apiTradeAvailable: boolean;
  forQualInvestor: boolean;
  weekend: boolean;
}

export interface InstrumentsResponse {
  contractVersion: number;
  items: InstrumentSummary[];
}

export interface InstrumentCardResponse {
  contractVersion: number;
  instrument: InstrumentCard;
}
