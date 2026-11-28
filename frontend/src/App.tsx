import { useMemo } from "react";

import Button from "./components/ui/Button";

import CheckCard from "./components/CheckCard";
import { formatLots } from "./components/CheckCard/format";
import { ORDER_STATUS_LABELS } from "./domain/order";
import OrderForm from "./components/OrderForm";
import { useCheckFlow } from "./hooks/useCheckFlow";
import "./App.css";

export default function App(): React.ReactElement {
  const flow = useCheckFlow();
  const { form, status } = flow;

  const sendLabel = useMemo(() => {
    const action = form.direction === "buy" ? "купить" : "продать";
    return `Отправить в песочницу: ${action} ${formatLots(Number(form.quantity) || 0)}.`;
  }, [form.direction, form.quantity]);

  const canSend = status === "checked";

  return (
    <div className="page">
      <header className="page__header">
        <h1>Проверка заявки</h1>
        <p>Цифры по заявке до отправки: исполнение, издержки, портфель и события.</p>
      </header>

      <main className="page__grid">
        <section aria-label="Заявка" className="page__panel">
          <OrderForm
            value={form}
            accounts={flow.accounts}
            errors={flow.fieldErrors}
            disabled={status === "checking" || status === "sending"}
            onChange={flow.setField}
            onCheck={() => void flow.runCheck()}
          />
        </section>

        <section aria-label="Результат проверки" className="page__panel page__panel--result">
          {flow.accountsError ? (
            <p className="notice notice--error" role="alert">
              {flow.accountsError}
            </p>
          ) : null}

          {status === "checking" ? (
            <div className="skeleton" aria-live="polite">
              <p>Проверка идёт: запрашиваем стакан, портфель и события.</p>
              <div className="skeleton__line" />
              <div className="skeleton__line skeleton__line--short" />
            </div>
          ) : null}

          {status === "stale" ? (
            <p className="notice" role="status">
              Заявка изменилась после проверки. Нажмите «Проверить», чтобы обновить карточку.
            </p>
          ) : null}

          {flow.error ? (
            <div className="notice notice--error" role="alert" aria-live="assertive">
              <strong>Не удалось</strong>
              <p>{flow.error.message || flow.error.code}</p>
              <Button variant="secondary" small onClick={() => void flow.retry()}>
                Повторить
              </Button>
            </div>
          ) : null}

          {flow.order ? (
            <div className="notice notice--success" role="status">
              <strong>Заявка отправлена.</strong>
              <p>
                Номер <span className="num">{flow.order.orderId}</span>, статус{" "}
                <span className="num">{ORDER_STATUS_LABELS[flow.order.status] ?? "не распознан"}</span>.
              </p>
            </div>
          ) : null}

          {flow.check ? (
            <CheckCard
              check={flow.check}
              applying={status === "checking"}
              narrative={flow.narrative}
              narrativeLoading={flow.narrativeLoading}
              investigation={flow.investigation}
              investigationLoading={flow.investigationLoading}
              journalError={flow.journalError}
              onApplyAlternative={(price) => void flow.applyAlternative(price)}
            />
          ) : (
            <p className="placeholder">Карточка появится после проверки заявки.</p>
          )}

          <Button block disabled={!canSend} onClick={() => void flow.send()}>
            {sendLabel}
          </Button>
        </section>
      </main>
    </div>
  );
}
