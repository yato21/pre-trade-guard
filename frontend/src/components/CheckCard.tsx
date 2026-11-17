import { useId } from "react";
import type { ReactElement } from "react";

import type { CheckResponse, Flag } from "../api/types";

import "./CheckCard.css";

export interface CheckCardProps {
  check: CheckResponse;
  onApplyAlternative?: (price: string) => void;
  applying?: boolean;
}

const FLAG_ORDER: readonly Flag["id"][] = [
  "slippage",
  "concentration",
  "margin",
  "costs",
  "eligibility",
];

const FLAG_TITLES: Record<Flag["id"], string> = {
  slippage: "Проскальзывание",
  concentration: "Концентрация",
  margin: "Запас под ГО",
  costs: "Затраты и события",
  eligibility: "Право на сделку",
};

const SEVERITY: Record<Flag["severity"], { label: string; icon: string }> = {
  ok: { label: "ок", icon: "✓" },
  info: { label: "к сведению", icon: "i" },
  warning: { label: "внимание", icon: "!" },
};

const DIRECTION_LABELS: Record<CheckResponse["order"]["direction"], string> = {
  buy: "Покупка",
  sell: "Продажа",
};

const ORDER_TYPE_LABELS: Record<CheckResponse["order"]["orderType"], string> = {
  limit: "Лимитная",
  market: "Рыночная",
  bestprice: "Лучшая цена",
};

const SNAPSHOT_FORMATTER = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

function formatSnapshot(snapshotAt: string): string {
  const date = new Date(snapshotAt);
  if (Number.isNaN(date.getTime())) {
    return snapshotAt;
  }
  return SNAPSHOT_FORMATTER.format(date);
}

function formatLots(quantity: number): string {
  const absolute = Math.abs(quantity);
  const lastDigit = absolute % 10;
  const lastTwoDigits = absolute % 100;
  if (lastDigit === 1 && lastTwoDigits !== 11) {
    return `${quantity} лот`;
  }
  if (
    lastDigit >= 2 &&
    lastDigit <= 4 &&
    (lastTwoDigits < 12 || lastTwoDigits > 14)
  ) {
    return `${quantity} лота`;
  }
  return `${quantity} лотов`;
}

function formatCoverage(coverage: number): string {
  return `${(coverage * 100).toFixed(1)}%`;
}

function formatProbability(probability: number): string {
  return `${(probability * 100).toFixed(1).replace(/\.0$/, "")}%`;
}

const FLAG_VALUE_LABELS: Record<string, string> = {
  slippageBps: "Проскальзывание, б.п.",
  shareAfter: "Доля после, %",
  sufficiency: "Достаточность, %",
  marginRub: "Запас, ₽",
  totalBps: "Итого, б.п.",
  feesBps: "Комиссии, б.п.",
  impactBps: "Влияние, б.п.",
  delayBps: "Задержка, б.п.",
  opportunityBps: "Упущенная часть, б.п.",
  statusNormal: "Торговый статус",
  orderTypeAvailable: "Тип заявки доступен",
  apiTradingAvailable: "API-торговля доступна",
};

function humanizeKey(name: string): string {
  return FLAG_VALUE_LABELS[name] ?? name.replace(/([a-z])([A-Z])/g, "$1 $2");
}

function formatFlagValue(name: string, value: unknown): string {
  if (typeof value === "number" && (name.endsWith("Available") || name === "statusNormal")) {
    return value ? "да" : "нет";
  }
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return String(value);
  }
  const magnitude = Math.abs(value);
  if (magnitude === 0) {
    return "0";
  }
  if (magnitude >= 1000) {
    return new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(value);
  }
  return magnitude >= 1 ? value.toFixed(2) : value.toFixed(4);
}

function formatNumber(value: number): string {
  return String(value);
}

function currencyUnit(currency: string): string {
  return currency.toLowerCase() === "rub" ? "₽" : currency;
}

interface MetricRowProps {
  label: string;
  value: string;
  unit?: string;
}

function MetricRow({ label, value, unit }: MetricRowProps): ReactElement {
  return (
    <div className="check-card__row">
      <dt>{label}</dt>
      <dd>
        <span className="check-card__value num">{value}</span>
        {unit ? (
          <>
            {" "}
            <span className="check-card__unit">{unit}</span>
          </>
        ) : null}
      </dd>
    </div>
  );
}

export default function CheckCard({
  check,
  onApplyAlternative,
  applying = false,
}: CheckCardProps): ReactElement {
  const baseId = useId();
  const titleId = `${baseId}-title`;
  const executionId = `${baseId}-execution`;
  const isId = `${baseId}-is`;
  const flagsId = `${baseId}-flags`;
  const alternativeId = `${baseId}-alternative`;
  const warningsId = `${baseId}-warnings`;

  const alternative = check.alternative;
  const priceUnit = currencyUnit(check.instrument.priceCurrency);
  const isEstimated =
    check.execution.asIs.estimated || Boolean(alternative?.estimated);

  const orderedFlags = FLAG_ORDER.map((id) =>
    check.flags.find((flag) => flag.id === id),
  ).filter((flag): flag is Flag => flag !== undefined);

  return (
    <section className="check-card" aria-labelledby={titleId}>
      <header className="check-card__header">
        <div className="check-card__identity">
          <h2 className="check-card__title" id={titleId}>
            Последствия заявки
          </h2>
          <p className="check-card__instrument">
            <span className="check-card__ticker">
              {check.instrument.ticker}
            </span>
            <span className="check-card__class-code">
              {check.instrument.classCode}
            </span>
          </p>
        </div>
        <div className="check-card__meta">
          {isEstimated ? (
            <span className="check-card__badge">оценка</span>
          ) : null}
          <p className="check-card__order">
            <span>{DIRECTION_LABELS[check.order.direction]}</span>
            <span aria-hidden="true">·</span>
            <span>{formatLots(check.order.quantity)}</span>
            <span aria-hidden="true">·</span>
            <span>{ORDER_TYPE_LABELS[check.order.orderType]}</span>
          </p>
          <p className="check-card__snapshot">
            Снимок:{" "}
            <time dateTime={check.snapshotAt}>
              {formatSnapshot(check.snapshotAt)}
            </time>
          </p>
        </div>
      </header>

      <section className="check-card__section" aria-labelledby={executionId}>
        <h3 className="check-card__section-title" id={executionId}>
          Исполнение
        </h3>
        <dl className="check-card__list">
          <MetricRow
            label="VWAP"
            value={check.execution.asIs.vwap}
            unit={priceUnit}
          />
          <MetricRow
            label="Проскальзывание"
            value={formatNumber(check.execution.asIs.slippageBps)}
            unit="б.п."
          />
          <MetricRow
            label="Худшая цена"
            value={check.execution.asIs.worstPrice}
            unit={priceUnit}
          />
          <MetricRow
            label="Покрытие стакана"
            value={formatCoverage(check.execution.asIs.coverage)}
          />
          <MetricRow
            label="Заполнено, лотов"
            value={formatNumber(check.execution.asIs.filledLots)}
          />
        </dl>
      </section>

      <section className="check-card__section" aria-labelledby={isId}>
        <h3 className="check-card__section-title" id={isId}>
          Разложение IS
        </h3>
        <dl className="check-card__list">
          <MetricRow
            label="Задержка"
            value={formatNumber(check.execution.is.delayBps)}
            unit="б.п."
          />
          <MetricRow
            label="Влияние"
            value={formatNumber(check.execution.is.impactBps)}
            unit="б.п."
          />
          <MetricRow
            label="Неисполненная часть"
            value={formatNumber(check.execution.is.opportunityBps)}
            unit="б.п."
          />
          <MetricRow
            label="Комиссии"
            value={formatNumber(check.execution.is.feesBps)}
            unit="б.п."
          />
          <div className="check-card__row check-card__row--total">
            <dt>Итог</dt>
            <dd className="check-card__total">
              <span>
                <span className="check-card__value num">
                  {formatNumber(check.execution.is.totalBps)}
                </span>{" "}
                <span className="check-card__unit">б.п.</span>
              </span>
              <span>
                <span className="check-card__value num">
                  {check.execution.is.totalRub}
                </span>{" "}
                <span className="check-card__unit">{priceUnit}</span>
              </span>
            </dd>
          </div>
        </dl>
      </section>

      <section className="check-card__section" aria-labelledby={flagsId}>
        <h3 className="check-card__section-title" id={flagsId}>
          Проверки
        </h3>
        {orderedFlags.length === 0 ? (
          <p className="check-card__empty">Проверки не вернулись</p>
        ) : (
          <div className="check-card__flags">
            {orderedFlags.map((flag) => {
              const severity = SEVERITY[flag.severity];
              const flagTitleId = `${baseId}-flag-${flag.id}`;
              return (
                <article
                  className={`check-card__flag check-card__flag--${flag.severity}`}
                  key={flag.id}
                  aria-labelledby={flagTitleId}
                >
                  <div className="check-card__flag-head">
                    <h4 className="check-card__flag-title" id={flagTitleId}>
                      {FLAG_TITLES[flag.id]}
                    </h4>
                    <span
                      className={`check-card__severity check-card__severity--${flag.severity}`}
                    >
                      <span
                        className="check-card__severity-icon"
                        aria-hidden="true"
                      >
                        {severity.icon}
                      </span>
                      <span>{severity.label}</span>
                    </span>
                    {flag.estimated ? (
                      <span className="check-card__badge">оценка</span>
                    ) : null}
                  </div>
                  <p className="check-card__flag-message">{flag.message}</p>
                  {Object.keys(flag.values).length > 0 ? (
                    <dl className="check-card__list check-card__flag-values">
                      {Object.entries(flag.values).map(([name, value]) => (
                        <div className="check-card__row" key={name}>
                          <dt>{humanizeKey(name)}</dt>
                          <dd>
                            <span className="check-card__value num">
                              {formatFlagValue(name, value)}
                            </span>
                          </dd>
                        </div>
                      ))}
                    </dl>
                  ) : null}
                </article>
              );
            })}
          </div>
        )}
      </section>

      <section className="check-card__section" aria-labelledby={alternativeId}>
        <h3 className="check-card__section-title" id={alternativeId}>
          Альтернатива
        </h3>
        {alternative ? (
          <div className="check-card__alternative">
            <dl className="check-card__list">
              <MetricRow
                label="Цена"
                value={alternative.price}
                unit={priceUnit}
              />
              <MetricRow
                label="Вероятность исполнения"
                value={formatProbability(
                  alternative.expectedFillProbability,
                )}
              />
              <MetricRow
                label="Ожидаемая стоимость"
                value={formatNumber(alternative.expectedCostBps)}
                unit="б.п."
              />
              <MetricRow
                label="Разница с текущим исполнением"
                value={formatNumber(alternative.deltaVsAsIsBps)}
                unit="б.п."
              />
            </dl>
            <button
              type="button"
              className="check-card__apply"
              disabled={applying}
              onClick={() => onApplyAlternative?.(alternative.price)}
            >
              Применить
            </button>
          </div>
        ) : (
          <p className="check-card__empty">Альтернатива не построена</p>
        )}
      </section>

      {check.warnings.length > 0 ? (
        <section className="check-card__section" aria-labelledby={warningsId}>
          <h3 className="check-card__section-title" id={warningsId}>
            Предупреждения
          </h3>
          <ul className="check-card__warnings">
            {check.warnings.map((warning, index) => (
              <li key={`${index}-${warning}`}>{warning}</li>
            ))}
          </ul>
        </section>
      ) : null}
    </section>
  );
}
