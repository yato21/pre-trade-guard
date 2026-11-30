import { type ReactElement, useCallback, useEffect, useMemo, useState } from "react";

import { type InstrumentCard } from "@/api/types";
import { DEFAULT_FORM, buildCheckRequest, parseQuantity, validateForm } from "@/domain/order";
import { type CheckApi, useCheckFlow } from "@/hooks/useCheckFlow";
import { type LiveHintApi, useLiveHint } from "@/hooks/useLiveHint";
import { formatLots, rub } from "@/lib/format";
import {
  CARD_TITLE,
  CHECK_BLOCKED_TITLE,
  CHECK_ERROR_TITLE,
  CHECK_RETRY_ACTION,
  CTA_CAPTIONS,
  CTA_LABELS,
  DIRECTION_ACTIONS,
  DIRECTION_LABELS,
  FORM_ERROR_HINT,
  ORDER_STATUS_LABELS,
  ORDER_STATUS_UNKNOWN,
  ctaOrderCaption,
  ctaSandboxCaption,
} from "@/lib/labels";
import HintCard, { type HintBlockedView } from "@/components/hint";
import { instrumentView, checkBelongsToCard } from "@/components/order/instrument";
import Sheet from "@/components/ui/Sheet";
import CtaBar from "./CtaBar";
import LiveHintLine from "./LiveHintLine";
import OrderHeader from "./OrderHeader";
import OrderSheet from "./OrderSheet";
import DirectionSwitch from "./fields/DirectionSwitch";
import PriceField from "./fields/PriceField";
import QuantityField from "./fields/QuantityField";
import TypeChip from "./fields/TypeChip";

interface OrderScreenProps {
  api?: Partial<CheckApi>;
  liveApi?: LiveHintApi;
}

/**
 * Экран заявки: шапка с выбором бумаги, белый лист полей, живая строка подсказки
 * и нижняя кнопка. Детали проверки открываются листом по требованию — форма при
 * этом остаётся на месте и не блокируется.
 */
export default function OrderScreen({ api, liveApi }: OrderScreenProps): ReactElement {
  // Количество пустое: подсказка не считается, пока клиент не ввёл заявку.
  const flow = useCheckFlow(api, { ...DEFAULT_FORM, quantity: "" });
  const { form, accounts } = flow;
  // Бумага выбирается в каталоге: до выбора экран не выбирает её за клиента (C-024).
  const [instrumentCard, setInstrumentCard] = useState<InstrumentCard | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);

  const errors = useMemo(() => validateForm(form), [form]);
  const request = useMemo(
    () => (Object.keys(errors).length > 0 ? null : buildCheckRequest(form)),
    [errors, form],
  );

  // Сообщения показываем у поля, которое клиент уже заполнил: пустая форма
  // объясняется строкой подсказки и подписью под кнопкой.
  const quantityError = String(form.quantity).trim() === "" ? null : errors.quantity ?? null;
  const priceError = form.price.trim() === "" ? null : errors.price ?? null;
  const formError = errors.quantity ?? errors.price ?? errors.accountId ?? errors.ticker ?? null;

  const live = useLiveHint(request, liveApi ? { api: liveApi } : undefined);
  const { adopt, loadDetails, reset, setField } = flow;

  const onSelectInstrument = useCallback(
    (card: InstrumentCard) => {
      setInstrumentCard(card);
      // Смена бумаги забывает прежний ответ: иначе его числа и текст живут, пока не
      // придёт новый, и лист показывает чужую бумагу (C-024, B1).
      reset();
      // Тикер и класс бумаги приходят из карточки: экран их больше не угадывает.
      setField({ ticker: card.ticker, classCode: card.classCode });
    },
    [reset, setField],
  );

  useEffect(() => {
    if (live.check && live.checkRequest) {
      adopt(live.check, live.checkRequest);
    }
  }, [live.check, live.checkRequest, adopt]);

  const openSheet = useCallback(() => setSheetOpen(true), []);
  const closeSheet = useCallback(() => setSheetOpen(false), []);

  /**
   * Ответ, который лист имеет право показать: тот же гвард, что у шапки. Чужой ответ
   * (бумагу уже переключили, а он ещё в полёте) не даёт ни чисел, ни текста — лист
   * пуст до новой проверки, и это честнее, чем показать числа прежней бумаги.
   */
  const checkForCard = useMemo(
    () => (checkBelongsToCard(flow.check, instrumentCard) ? flow.check : null),
    [flow.check, instrumentCard],
  );

  /**
   * Детали листа идут за текущим ответом: лист можно открыть до первой проверки (тогда
   * текст догружается, когда ответ придёт), а пока лист открыт — числа в карточке и её
   * текст принадлежат одному ответу. Пока лист закрыт, модель не вызывается вовсе.
   */
  useEffect(() => {
    if (sheetOpen && checkForCard) {
      loadDetails();
    }
  }, [sheetOpen, checkForCard, loadDetails]);

  const instrument = useMemo(
    () => instrumentView(instrumentCard, flow.check),
    [instrumentCard, flow.check],
  );

  const parsedQuantity = parseQuantity(String(form.quantity));
  const quantity = typeof parsedQuantity === "number" ? parsedQuantity : 0;
  const lotSize = instrument.lotSize;
  // Контракт считает количество в лотах, поэтому сумма заявки — это ещё и лот.
  // Цена середины — как считает бэкенд (order_notional по book.mid в is_cost.py и
  // check_service.py); до ответа проверки цены нет, и у лимитной заявки её даёт
  // предел клиента, чтобы сумма считалась сразу после выбора бумаги.
  // Размера лота нет — плашки нет: занизить сумму молча хуже, чем не показать её.
  const limitPrice =
    form.orderType === "limit" ? Number(form.price.trim().replace(",", ".")) : Number.NaN;
  const priceForNotional = instrument.price === null ? limitPrice : Number(instrument.price);
  const notional =
    Number.isFinite(priceForNotional) && priceForNotional > 0 && quantity > 0 && lotSize
      ? priceForNotional * quantity * lotSize
      : null;

  const hint = live.hint;
  const sending = flow.status === "sending";

  // Отказ и сбой объясняются в листе одной карточкой: без чисел и с одним действием.
  const blockedView = useMemo<HintBlockedView | null>(() => {
    if (hint.kind === "blocked") {
      return {
        title: CHECK_BLOCKED_TITLE,
        message: hint.message,
        actionLabel: CHECK_RETRY_ACTION,
        onRetry: live.refresh,
      };
    }
    if (hint.kind === "error") {
      return {
        title: CHECK_ERROR_TITLE,
        message: hint.message,
        actionLabel: CHECK_RETRY_ACTION,
        onRetry: live.refresh,
      };
    }
    return null;
  }, [hint, live.refresh]);

  const cta = useMemo(() => {
    if (flow.order) {
      return {
        label: CTA_LABELS.sent,
        caption: ctaOrderCaption(
          flow.order.orderId,
          ORDER_STATUS_LABELS[flow.order.status] ?? ORDER_STATUS_UNKNOWN,
        ),
        disabled: true,
      };
    }
    if (sending) {
      return { label: CTA_LABELS.sending, caption: CTA_CAPTIONS.sending, disabled: true };
    }
    if (!form.ticker) {
      // Бумага не выбрана: заявку не из чего собрать, и под кнопкой объяснено почему.
      return {
        label: DIRECTION_ACTIONS[form.direction],
        caption: CTA_CAPTIONS.noInstrument,
        disabled: true,
      };
    }
    if (hint.kind === "blocked") {
      return {
        label: CTA_LABELS.blocked,
        caption:
          hint.reason === "qualification"
            ? CTA_CAPTIONS.qualification
            : CTA_CAPTIONS.profile,
        disabled: false,
        muted: true,
      };
    }
    if (hint.kind === "error") {
      // Проверка не удалась: покупку не блокируем (основной сценарий клиента важнее), но
      // подписываем честно — заявка уйдёт без нашей проверки, её перепроверит брокер.
      return {
        label: CTA_LABELS.withoutCheck(DIRECTION_ACTIONS[form.direction]),
        caption: CTA_CAPTIONS.withoutCheck,
        disabled: false,
      };
    }
    if (hint.kind === "checking") {
      // Проверка идёт — покупку это не блокирует: нажатие дождётся расчёта и отправит заявку.
      return { label: DIRECTION_ACTIONS[form.direction], caption: CTA_CAPTIONS.checking, disabled: false };
    }
    if (hint.kind === "ready") {
      return {
        label: DIRECTION_ACTIONS[form.direction],
        caption: ctaSandboxCaption(rub(hint.check.execution.is.totalRub)),
        disabled: sending,
      };
    }
    return {
      label: DIRECTION_ACTIONS[form.direction],
      // Форма собрана не полностью: под кнопкой говорим, чего не хватает.
      caption: formError ?? FORM_ERROR_HINT,
      disabled: true,
    };
  }, [flow.order, form.direction, form.ticker, formError, hint, sending]);

  const onCta = useCallback(() => {
    if (hint.kind === "blocked") {
      // Квалификация — ограничение брокера: показываем объяснение, но кнопку не выключаем.
      openSheet();
      return;
    }
    if (hint.kind === "error" || hint.kind === "checking") {
      // Проверка ещё идёт или не удалась: считаем при необходимости и отправляем — основной
      // сценарий официального клиента не должен ждать нашу подсказку.
      void flow.send();
      return;
    }
    void flow.send();
  }, [flow, hint.kind, openSheet]);

  return (
    <div className="flex min-h-dvh flex-col">
      <OrderHeader
        title={DIRECTION_LABELS[form.direction]}
        instrument={instrument}
        accounts={accounts}
        accountId={form.accountId}
        onAccountChange={(accountId) => flow.setField({ accountId })}
        onSelectInstrument={onSelectInstrument}
        onBack={() => undefined}
        onBook={openSheet}
        onCheck={openSheet}
        attention={hint.kind === "ready" ? hint.level === "warn" : hint.kind !== "idle"}
      />

      <OrderSheet>
        <div className="flex items-center gap-2">
          <TypeChip
            value={form.orderType}
            onChange={(orderType) => flow.setField({ orderType })}
          />
          <DirectionSwitch
            value={form.direction}
            // Смена направления сбрасывает цену: предел продавца и покупателя — разные.
            onChange={(direction) =>
              flow.setField({ direction, price: direction === form.direction ? form.price : "" })
            }
          />
        </div>

        {form.orderType === "limit" ? (
          <PriceField
            label={form.direction === "buy" ? "Купить не дороже" : "Продать не дешевле"}
            error={priceError ?? flow.fieldErrors.price ?? null}
            value={form.price}
            onChange={(value) => flow.setField({ price: value })}
          />
        ) : null}

        <QuantityField
          error={quantityError ?? flow.fieldErrors.quantity ?? null}
          value={String(form.quantity)}
          onChange={(value) => flow.setField({ quantity: parseQuantity(value) })}
          onStep={(delta) => {
            const next = Math.max(0, (Number(form.quantity) || 0) + delta);
            flow.setField({ quantity: next });
          }}
        />

        {notional !== null ? (
          <div className="-mx-sheet mt-3 flex min-h-11 items-center px-sheet">
            <span
              data-testid="notional-pill"
              className="inline-flex h-9 items-center rounded-pill bg-field px-2.5 text-caption font-medium text-text-3"
            >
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

      <Sheet open={sheetOpen} onClose={closeSheet} label={CARD_TITLE}>
        <HintCard
          check={checkForCard}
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
    </div>
  );
}
