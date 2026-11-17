import { useMemo } from "react";

import CheckCard from "./components/CheckCard";
import OrderForm from "./components/OrderForm";
import { useCheckFlow } from "./flow/useCheckFlow";
import "./styles/tokens.css";
import "./App.css";

export default function App(): React.ReactElement {
  const flow = useCheckFlow();
  const { form, status } = flow;

  const sendLabel = useMemo(() => {
    const action = form.direction === "buy" ? "купить" : "продать";
    return `Отправить в песочницу: ${action} ${form.quantity || 0} лот.`;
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
              <strong>{flow.error.code}</strong>
              <p>{flow.error.message}</p>
              <button type="button" className="button button--secondary" onClick={() => void flow.retry()}>
                Повторить
              </button>
            </div>
          ) : null}

          {flow.order ? (
            <div className="notice notice--success" role="status">
              <strong>Заявка отправлена.</strong>
              <p>
                Номер <span className="num">{flow.order.orderId}</span>, статус{" "}
                <span className="num">{flow.order.status}</span>.
              </p>
            </div>
          ) : null}

          {flow.check ? (
            <CheckCard check={flow.check} onApplyAlternative={(price) => void flow.applyAlternative(price)} />
          ) : (
            <p className="placeholder">Карточка появится после проверки заявки.</p>
          )}

          <button
            type="button"
            className="button button--primary"
            disabled={!canSend}
            onClick={() => void flow.send()}
          >
            {sendLabel}
          </button>
        </section>
      </main>
    </div>
  );
}
