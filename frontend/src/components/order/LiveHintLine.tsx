import { type ReactElement } from "react";

import { type Flag } from "@/api/types";
import { type HintState } from "@/domain/hint";
import { formatLots, bps, formatCoverageShort, formatPercentValue, rub } from "@/lib/format";
import { BLOCKED_LINE_TEXT, CHECK_BLOCKED_TITLE, CHECK_ERROR_TITLE } from "@/lib/labels";

interface LiveHintLineProps {
  hint: HintState;
  quantity: number;
  onOpen: () => void;
  onRetry: () => void;
}

const BASE =
  "mt-3 flex w-full items-start gap-2.5 rounded-field border border-border bg-base p-3 text-left text-body";

/** Число из флагов концентрации: доля бумаги и сектора после сделки. */
function concentrationShares(flags: Flag[]): { share: number; sector: number } | null {
  const flag = flags.find((item) => item.id === "concentration");
  const share = Number(flag?.values.shareAfter);
  const sector = Number(flag?.values.sectorAfter);
  return Number.isFinite(share) && Number.isFinite(sector) ? { share, sector } : null;
}

/**
 * Живая строка под всеми полями: единственное место, где клиент видит
 * последствия до нажатия «Купить». Числа приходят готовыми из проверки,
 * здесь ничего не считается.
 */
export default function LiveHintLine({
  hint,
  quantity,
  onOpen,
  onRetry,
}: LiveHintLineProps): ReactElement {
  if (hint.kind === "idle") {
    return (
      <div data-testid="live-hint" className={`${BASE} text-text-3`} role="status">
        <Dot className="bg-text-3" />
        <span>Введите количество — посчитаем последствия заявки.</span>
      </div>
    );
  }

  if (hint.kind === "checking") {
    return (
      <div data-testid="live-hint" className={`${BASE} text-text-2`} role="status" aria-live="polite">
        <Dot className="bg-positive opacity-60" />
        <span className="opacity-60">Считаем по свежему стакану...</span>
      </div>
    );
  }

  if (hint.kind === "blocked") {
    return (
      <button
        type="button"
        data-testid="live-hint"
        onClick={onOpen}
        className={`${BASE} border-transparent bg-negative-pale`}
      >
        <Dot className="bg-negative" />
        <span>
          <b className="font-bold text-text">{CHECK_BLOCKED_TITLE}</b>
          <br />
          {BLOCKED_LINE_TEXT[hint.reason]}
        </span>
        <Go>Подробнее ›</Go>
      </button>
    );
  }

  if (hint.kind === "error") {
    return (
      <button
        type="button"
        data-testid="live-hint"
        onClick={onRetry}
        className={`${BASE} border-transparent bg-negative-pale`}
      >
        <Dot className="bg-negative" />
        <span>
          <b className="font-bold text-text">{CHECK_ERROR_TITLE}</b>
          <br />
          {hint.message}
        </span>
        <Go>Повторить ›</Go>
      </button>
    );
  }

  const { check, level } = hint;
  const coverage = check.execution.asIs.coverage;
  const costs = check.execution.is;
  const shortfall = coverage < 1;
  // Как в макете: при предупреждении строка называет процент исполнения,
  // а «Исполнится целиком» живёт только в спокойном состоянии.
  const head =
    shortfall || level === "warn"
      ? `${formatCoverageShort(coverage)} исполнения`
      : "Исполнится целиком";
  const shares = level === "warn" && !shortfall ? concentrationShares(check.flags) : null;

  return (
    <button
      type="button"
      data-testid="live-hint"
      onClick={onOpen}
      className={`${BASE} ${level === "warn" ? "border-transparent bg-warning-pale" : "text-text-2"}`}
    >
      <Dot className={level === "warn" ? "bg-warning" : "bg-positive"} />
      <span>
        {head} · издержки{" "}
        <b className="font-bold tabular-nums text-text">{rub(costs.totalRub)}</b>{" "}
        <span className="tabular-nums">({bps(costs.totalBps)})</span>
        {shortfall ? (
          <>
            <br />
            исполнится{" "}
            <b className="font-bold tabular-nums text-text">
              {check.execution.asIs.filledLots} из {formatLots(quantity)}
            </b>{" "}
            — дальше очередь
          </>
        ) : null}
        {shares ? (
          <>
            <br />
            {shares.share > 100 ? (
              <>
                позиция <b className="font-bold text-text">больше портфеля</b>
              </>
            ) : shares.sector > 100 ? (
              <>
                заявка — <b className="font-bold tabular-nums text-text">{formatPercentValue(shares.share)}</b>{" "}
                портфеля, <b className="font-bold text-text">сектор больше портфеля</b>
              </>
            ) : (
              <>
                заявка — <b className="font-bold tabular-nums text-text">{formatPercentValue(shares.share)}</b>{" "}
                портфеля и <span className="tabular-nums">{formatPercentValue(shares.sector)}</span> сектора
              </>
            )}
          </>
        ) : null}
      </span>
      <Go>{level === "warn" ? "Разобрать ›" : "Что это значит ›"}</Go>
    </button>
  );
}

function Dot({ className }: { className: string }): ReactElement {
  return <span className={`mt-2 size-2 flex-none rounded-full ${className}`} aria-hidden="true" />;
}

function Go({ children }: { children: React.ReactNode }): ReactElement {
  return (
    <span className="ml-auto self-center whitespace-nowrap text-caption text-text-2">{children}</span>
  );
}
