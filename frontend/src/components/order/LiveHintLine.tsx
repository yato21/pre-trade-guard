import type { ReactElement } from "react";

import type { HintState } from "../../domain/hint";
import { formatCoverage } from "../CheckCard/format";
import { bps, rub } from "./format";

export interface LiveHintLineProps {
  hint: HintState;
  quantity: number;
  onOpen: () => void;
  onRetry: () => void;
}

const BASE =
  "mt-3 flex w-full items-start gap-2.5 rounded-l border border-border bg-base p-3 text-left text-body";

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
      <div className={`${BASE} text-text-3`} role="status">
        <Dot className="bg-text-3" />
        <span>Введите количество — посчитаем последствия заявки.</span>
      </div>
    );
  }

  if (hint.kind === "checking") {
    return (
      <div className={`${BASE} text-text-2`} role="status" aria-live="polite">
        <Dot className="bg-positive opacity-60" />
        <span className="opacity-60">Считаем по свежему стакану…</span>
      </div>
    );
  }

  if (hint.kind === "blocked") {
    return (
      <button
        type="button"
        onClick={onOpen}
        className={`${BASE} border-transparent bg-negative-pale`}
      >
        <Dot className="bg-negative" />
        <span>
          <b className="font-medium text-text">Проверка не выполнена</b>
          <br />
          {hint.message}
        </span>
        <Go>Подробнее ›</Go>
      </button>
    );
  }

  if (hint.kind === "error") {
    return (
      <button
        type="button"
        onClick={onRetry}
        className={`${BASE} border-transparent bg-negative-pale`}
      >
        <Dot className="bg-negative" />
        <span>
          <b className="font-medium text-text">Проверка не удалась</b>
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
  const head = shortfall
    ? `${formatCoverage(coverage)} исполнения · издержки ${rub(costs.totalRub)} (${bps(costs.totalBps)})`
    : `Исполнится целиком · издержки ${rub(costs.totalRub)} (${bps(costs.totalBps)})`;

  return (
    <button
      type="button"
      onClick={onOpen}
      className={`${BASE} ${level === "warn" ? "border-transparent bg-warning-pale" : "text-text-2"}`}
    >
      <Dot className={level === "warn" ? "bg-warning" : "bg-positive"} />
      <span>
        {head}
        {shortfall ? (
          <>
            <br />
            исполнится <b className="font-medium text-text">{check.execution.asIs.filledLots}</b> из{" "}
            {quantity} шт — дальше очередь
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
