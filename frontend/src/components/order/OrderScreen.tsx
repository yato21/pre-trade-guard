import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import {
  DEFAULT_FORM,
  DIRECTION_LABELS,
  ORDER_STATUS_LABELS,
  buildCheckRequest,
  parseQuantity,
  validateForm,
} from "../../domain/order";
import { instrumentView } from "../../domain/instrument";
import { useCheckFlow, type CheckApi } from "../../hooks/useCheckFlow";
import { useLiveHint, type LiveHintApi } from "../../hooks/useLiveHint";
import HintCard, { type HintBlockedView } from "../hint";
import { formatLots } from "../hint/format";
import Sheet from "../overlay/Sheet";
import CtaBar from "./CtaBar";
import LiveHintLine from "./LiveHintLine";
import OrderHeader from "./OrderHeader";
import OrderSheet from "./OrderSheet";
import PriceField from "./fields/PriceField";
import QuantityField from "./fields/QuantityField";
import TypeChip from "./fields/TypeChip";
import { rub } from "./format";

export interface OrderScreenProps {
  api?: Partial<CheckApi>;
  liveApi?: LiveHintApi;
}

/**
 * Экран заявки: шапка, белый лист полей, живая строка подсказки и нижняя
 * кнопка. Детали проверки открываются листом по требованию — форма при этом
 * остаётся на месте и не блокируется.
 */
export default function OrderScreen({ api, liveApi }: OrderScreenProps): ReactElement {
  // Количество пустое: подсказка не считается, пока клиент не ввёл заявку.
  const flow = useCheckFlow(api, { ...DEFAULT_FORM, quantity: "" });
  const { form, accounts } = flow;
  const [sheetOpen, setSheetOpen] = useState(false);

  const request = useMemo(() => {
    const errors = validateForm(form);
    return Object.keys(errors).length > 0 ? null : buildCheckRequest(form);
  }, [form]);

  const live = useLiveHint(request, liveApi ? { api: liveApi } : undefined);
  const { adopt, loadDetails } = flow;

  useEffect(() => {
    if (live.check && live.checkRequest) {
      adopt(live.check, live.checkRequest);
    }
  }, [live.check, live.checkRequest, adopt]);

  const openSheet = useCallback(() => {
    setSheetOpen(true);
    loadDetails();
  }, [loadDetails]);

  const closeSheet = useCallback(() => setSheetOpen(false), []);

  const instrument = useMemo(
    () => instrumentView(form.ticker, flow.check),
    [form.ticker, flow.check],
  );

  const parsedQuantity = parseQuantity(String(form.quantity));
  const quantity = typeof parsedQuantity === "number" ? parsedQuantity : 0;
  const lotSize = instrument.lotSize ?? 1;
  // Контракт считает количество в лотах, поэтому сумма заявки — это ещё и лот.
  const notional =
    instrument.price && quantity ? Number(instrument.price) * quantity * lotSize : null;

  const hint = live.hint;
  const sending = flow.status === "sending";

  // Отказ и сбой объясняются в листе одной карточкой: без чисел и с одним действием.
  const blockedView = useMemo<HintBlockedView | null>(() => {
    if (hint.kind === "blocked") {
      return {
        title: "Проверка не выполнена",
        message: hint.message,
        actionLabel: "Повторить проверку",
        onRetry: live.refresh,
      };
    }
    if (hint.kind === "error") {
      return {
        title: "Проверка не удалась",
        message: hint.message,
        actionLabel: "Повторить проверку",
        onRetry: live.refresh,
      };
    }
    return null;
  }, [hint, live.refresh]);

  const cta = useMemo(() => {
    if (flow.order) {
      return {
        label: "Заявка отправлена",
        caption: `Номер ${flow.order.orderId} · ${ORDER_STATUS_LABELS[flow.order.status] ?? "статус неизвестен"}`,
        disabled: true,
      };
    }
    if (sending) {
      return { label: "Отправляем…", caption: "Заявка уходит в песочницу", disabled: true };
    }
    if (hint.kind === "blocked") {
      return {
        label: "Проверить не удалось",
        caption:
          hint.reason === "qualification"
            ? "Нужна квалификация инвестора — заявка не пройдёт"
            : "Профиль счёта не получен: квалификация не проверена",
        disabled: false,
        muted: true,
      };
    }
    if (hint.kind === "error") {
      return { label: "Проверить ещё раз", caption: hint.message, disabled: false };
    }
    if (hint.kind === "checking") {
      return { label: "Считаем…", caption: "Проверяем по свежему стакану", disabled: true };
    }
    if (hint.kind === "ready") {
      return {
        label: form.direction === "buy" ? "Купить" : "Продать",
        caption: `Песочница: ${rub(hint.check.execution.is.totalRub)} издержек, на биржу не уходит`,
        disabled: sending,
      };
    }
    return {
      label: form.direction === "buy" ? "Купить" : "Продать",
      caption: "Введите количество — проверим заявку",
      disabled: true,
    };
  }, [flow.order, form.direction, hint, sending]);

  const onCta = useCallback(() => {
    if (hint.kind === "error") {
      live.refresh();
      return;
    }
    if (hint.kind === "blocked") {
      openSheet();
      return;
    }
    void flow.send();
  }, [flow, hint.kind, live, openSheet]);

  return (
    <>
      <OrderHeader
        title={DIRECTION_LABELS[form.direction] ?? "Покупка"}
        instrument={instrument}
        accounts={accounts}
        accountId={form.accountId}
        onAccountChange={(accountId) => flow.setField({ accountId })}
        onBack={() => undefined}
        onBook={openSheet}
        onCheck={openSheet}
        attention={hint.kind === "ready" ? hint.level === "warn" : hint.kind !== "idle"}
      />

      <OrderSheet>
        <TypeChip
          value={form.orderType}
          onChange={(orderType) => flow.setField({ orderType })}
        />

        {form.orderType === "limit" ? (
          <PriceField
            label={form.direction === "buy" ? "Купить не дороже" : "Продать не дешевле"}
            value={form.price}
            editable
            onChange={(value) => flow.setField({ price: value })}
          />
        ) : (
          <PriceField label="Цена" value="" editable={false} onChange={() => undefined} />
        )}

        <QuantityField
          value={String(form.quantity)}
          onChange={(value) => flow.setField({ quantity: parseQuantity(value) })}
          onStep={(delta) => {
            const next = Math.max(0, (Number(form.quantity) || 0) + delta);
            flow.setField({ quantity: next });
          }}
        />

        {notional !== null ? (
          <div className="-mx-sheet mt-3 flex min-h-11 items-center px-sheet">
            <span className="inline-flex h-9 items-center rounded-pill bg-field px-2.5 text-caption font-medium text-text-3">
              ≈ {rub(notional)} за {formatLots(quantity)}
            </span>
          </div>
        ) : null}

        <LiveHintLine
          hint={hint}
          quantity={quantity}
          onOpen={openSheet}
          onRetry={live.refresh}
        />

        <CtaBar
          label={cta.label}
          caption={cta.caption}
          disabled={cta.disabled}
          muted={cta.muted}
          onClick={onCta}
        />
      </OrderSheet>

      <Sheet open={sheetOpen} onClose={closeSheet} label="Последствия заявки">
        <HintCard
          check={flow.check}
          blocked={blockedView}
          applying={flow.status === "checking"}
          narrative={flow.narrative}
          narrativeLoading={flow.narrativeLoading}
          investigation={flow.investigation}
          investigationLoading={flow.investigationLoading}
          journalError={flow.journalError}
          onApplyAlternative={(next) => void flow.applyAlternative(next)}
        />
      </Sheet>
    </>
  );
}
