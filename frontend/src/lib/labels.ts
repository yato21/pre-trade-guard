import { type Direction, type InstrumentKind, type OrderType } from "@/api/types";
import { pluralRu } from "@/lib/format";

/**
 * Подписи и варианты выбора для интерфейса — в одном месте (ADR-0029).
 *
 * Раньше это лежало в `domain/order.ts` вперемешку с типами, правилами
 * валидации и сборкой запроса: файл отвечал и за домен, и за текст на экране.
 * Тексты принадлежат интерфейсу, а не домену; когда появится второй язык,
 * этот файл становится словарём-каталогом (`locals/`) и его никуда не надо
 * искать — все строки уже здесь.
 */
export const DIRECTION_OPTIONS: { value: Direction; label: string }[] = [
  { value: "buy", label: "Купить" },
  { value: "sell", label: "Продать" },
];

/** Действие кнопки: «Купить»/«Продать» — те же слова, что в переключателе направления. */
export const DIRECTION_ACTIONS: Record<Direction, string> = Object.fromEntries(
  DIRECTION_OPTIONS.map((option) => [option.value, option.label]),
) as Record<Direction, string>;

export const ORDER_TYPE_OPTIONS: { value: OrderType; label: string }[] = [
  { value: "limit", label: "Лимитная" },
  { value: "market", label: "Рыночная" },
  { value: "bestprice", label: "Лучшая цена" },
];

/** Подписи пилюли типа заявки: длиннее, чем пункт списка, поэтому отдельный словарь. */
export const ORDER_TYPE_CHIP_LABELS: Record<OrderType, string> = {
  limit: "Лимитная заявка",
  market: "Рыночная заявка",
  bestprice: "Лучшая цена",
};

/** Подписи направления в шапке карточки: «Покупка», а не «Купить». */
export const DIRECTION_LABELS: Record<Direction, string> = {
  buy: "Покупка",
  sell: "Продажа",
};

/** Статусы заявки из ответа брокера: словарь нужен экрану заявки, а не карточке. */
export const ORDER_STATUS_LABELS: Record<string, string> = {
  EXECUTION_REPORT_STATUS_NEW: "принята",
  EXECUTION_REPORT_STATUS_FILL: "исполнена",
  EXECUTION_REPORT_STATUS_PARTIALLYFILL: "исполнена частично",
  EXECUTION_REPORT_STATUS_REJECTED: "отклонена",
  EXECUTION_REPORT_STATUS_CANCELLED: "отменена",
};

/** Статус, которого нет в словаре: показываем данные, но не выдумываем слово. */
export const ORDER_STATUS_UNKNOWN = "статус неизвестен";

/** Тексты выбора бумаги: подписи живут в одном словаре, а не внутри компонента (ADR-0029). */
export const PICKER_PLACEHOLDER = "Выбрать бумагу";
export const PICKER_EMPTY_HINT = "Начните вводить тикер или название";
export const PICKER_LOADING = "Ищем бумагу...";
export const PICKER_UNAVAILABLE = "Каталог недоступен";
export const PICKER_TOO_OFTEN = "Слишком часто: повторите позже";
/** Подписи поля поиска и списка каталога: имя региона и подсказка в поле. */
export const PICKER_SEARCH_LABEL = "Поиск бумаги";
export const PICKER_QUERY_PLACEHOLDER = "Тикер или название";
export const PICKER_LIST_LABEL = "Бумаги";
export const PICKER_RETRY = "Повторить";

/** Отказ по бюджету с известным ожиданием: клиенту нужно понять, сколько ждать. */
export function pickerTooOftenWait(seconds: number): string {
  return `Слишком часто: подождите ${seconds} с`;
}

/** Сколько бумаг нашлось: текст для диктора — смена состояния списка должна быть слышна (C-024). */
export function pickerFound(count: number): string {
  return `Найдено: ${count} ${pluralRu(count, ["бумага", "бумаги", "бумаг"])}`;
}

/** Классы каталога в человеческом виде: «акция», а не `share`. */
export const INSTRUMENT_KIND_LABELS: Record<InstrumentKind, string> = {
  share: "акция",
  etf: "фонд",
  bond: "облигация",
};

export const PICKER_QUAL_MARK = "только для квала";
export const PICKER_WEEKEND_MARK = "выходные";

/** Заголовок карточки: он же имя листа, в котором карточка открывается. */
export const CARD_TITLE = "Последствия заявки";

/** Заголовки секций карточки: по этому имени диктор и тесты находят регион. */
/**
 * Почему текст карточки собран без модели.
 *
 * Причина приходит в поле `reason`: `disabled` (модель не настроена), `model:*` (модель
 * не ответила), `empty` (пустой ответ), `numbers` (модель придумала числа, которых нет
 * в расчёте), `unexpected:*`. Пользователю важно видеть причину, а не общую фразу.
 */
/**
 * Почему объяснение аномалий собрано кодом.
 *
 * Причины расследования: `no_evidence` (инструменты не дали данных), `empty` (пустой
 * ответ), `numbers` (в тексте числа вне расчёта), `tickers` (бумаги вне портфеля),
 * `timeout`, `disabled`, `network`.
 */
export function INVESTIGATION_DEGRADED_NOTE(reason?: string | null): string {
  if (reason === "no_evidence") {
    return "Объяснение собрано кодом: инструменты не дали данных для рассуждения.";
  }
  if (reason === "empty") {
    return "Объяснение собрано кодом: модель вернула пустой ответ.";
  }
  if (reason === "numbers") {
    return "Объяснение собрано кодом: в ответе модели были числа, которых нет в расчёте.";
  }
  if (reason === "tickers") {
    return "Объяснение собрано кодом: в ответе модели были бумаги вне портфеля.";
  }
  if (reason === "timeout") {
    return "Объяснение собрано кодом: расследование не уложилось в отведённое время.";
  }
  if (reason === "network") {
    return "Объяснение недоступно: сервис расследования не ответил.";
  }
  if (reason === "disabled") {
    return "Объяснение собрано кодом: модель на сервере не настроена.";
  }
  return "Объяснение собрано кодом.";
}

export function NARRATIVE_DEGRADED_NOTE(reason?: string | null): string {
  if (!reason) {
    return "Текст собран без модели: числа и оценки выше посчитаны кодом.";
  }
  if (reason === "disabled") {
    return "Текст собран кодом: модель на сервере не настроена.";
  }
  if (reason.startsWith("model:")) {
    return "Текст собран кодом: модель не ответила (таймаут или сбой провайдера).";
  }
  if (reason === "empty") {
    return "Текст собран кодом: модель вернула пустой ответ.";
  }
  if (reason === "numbers") {
    return "Текст собран кодом: в ответе модели были числа, которых нет в расчёте, — показан проверенный шаблон.";
  }
  if (reason === "tickers") {
    return "Текст собран кодом: в ответе модели были бумаги вне портфеля — показан проверенный шаблон.";
  }
  return `Текст собран кодом: ${reason}.`;
}

export const CARD_SECTIONS = {
  costs: "Полные издержки",
  execution: "Исполнение сейчас",
  risks: "Риски после сделки",
  alternative: "Другой вариант · лимит",
  narrative: "Что это значит",
  investigation: "Что могло повлиять",
} as const;

export const STATUS_LABELS = {
  ok: "норма",
  info: "внимание",
  warning: "предупреждение",
  critical: "критично",
} as const;

/** Подписи карточки, которые не зависят от ответа проверки. */
export const HINT_TEXT = {
  estimated: "оценка",
  noData: "нет данных",
  notChecked: "не проверено",
  notCalculated: "не рассчитана",
  margin: "Маржа",
  marginSafe: "с запасом",
  marginNear: "близко к порогу",
  marginUnset: "порог не задан",
  marginCall: "требование о внесении",
  marginDistanceMissing: "расстояние до требования не получено",
  marginThresholdMissing: "минимальную маржу брокер не задал",
  marginNoRate: "нет риск-ставки по бумаге",
  marginNoStarting: "начальная маржа счёта нулевая",
  marginFromBroker: "по данным брокера",
  eligibility: "Право на сделку",
  eligibilityRestricted: "ограничено",
  eligibilityPartial: "часть статусов не получена",
  sectorShare: "Доля сектора",
  shareOverPortfolio: "больше портфеля",
  shareOverHundred: "больше 100 %",
  shareTimes: (multiple: number) => `в ${multiple.toFixed(1).replace(".", ",")} раза` ,
  dividends: "Дивиденды",
  dividendPerShare: "Дивиденд на акцию",
  dividendNotCalculated: "не рассчитан",
  checksMissing: "Проверки рисков",
  checksMissingValue: "не получено",
  costNoData: "нет оценки",
  costsHigh: "высокие",
  orderValue: "Стоимость заявки",
  executionFull: "полностью",
  executionPartial: "частично",
  executionQueued: "в очередь",
  executionUnknown: "не получено",
  executionNoEstimate: "нет оценки",
  executionQueuedNote: "Заявка останется в очереди",
  executionUnknownNote: "Судьба заявки не пришла в ответе: показываем только пришедшие числа",
  executionEstimatedRemainder: "Остаток за видимым стаканом — оценка",
  executionUnknownRemainder: "Остаток за видимым стаканом не оценён",
  averagePrice: "Средняя цена",
  worstPrice: "Крайняя цена",
  limitPrice: "Лимит",
  remainderCost: "Издержки остатка",
  estimateRange: "Диапазон оценки",
  alternativePrice: "Цена",
  alternativeQueue: "Впереди в очереди",
  alternativeEmpty: "Альтернативная цена не рассчитана",
  alternativeDepth: "видна не вся глубина",
  alternativeApply: "Применить",
  spread: "Спред",
  priceMove: "Движение цены",
  event: "Событие по бумаге",
  today: "сегодня",
  narrativeWaiting: "Текст готовится...",
  narrativeMissing: "Пояснение ещё не получено.",
  investigationWaiting: "Расследование идёт...",
  investigationPending: "Проверка причин ещё не завершена.",
  investigationFailed: "Расследование не завершено.",
  investigationEmpty: "Причина не установлена: проверка не дала объяснения.",
  evidence: "Проверено",
} as const;

/** Человеческие названия источников: сырые имена инструментов не попадают в текст карточки. */
export const TOOL_LABELS: Record<string, string> = {
  invest_get_candles: "свечи",
  invest_get_orderbook: "стакан",
  invest_get_last_trades: "последние сделки",
  invest_get_trading_statuses: "торговый статус",
  invest_get_trading_schedule: "расписание торгов",
  invest_get_tech_analysis: "технический анализ",
  invest_get_share_dividends: "дивиденды",
  invest_get_bond_events: "события облигации",
  invest_get_bond_accrued: "накопленный купон",
  invest_get_risk_rates: "ставки риска",
  invest_get_news: "новости",
  invest_get_brand: "бренд",
  invest_get_asset_fundamentals: "фундаментальные показатели",
  invest_get_insider_deals: "сделки инсайдеров",
  invest_find_instrument: "поиск бумаги",
  invest_list_bonds: "список облигаций",
  invest_get_portfolio: "портфель",
  invest_get_orders: "заявки счёта",
  invest_get_broker_account_margin: "маржа счёта",
};

/** Отказ и сбой проверки: заголовки карточки и подпись единственного действия. */
export const CHECK_BLOCKED_TITLE = "Проверка не выполнена";
export const CHECK_ERROR_TITLE = "Проверка не удалась";
export const CHECK_RETRY_ACTION = "Повторить проверку";

/** Подпись под кнопкой, когда форма собрана не полностью. */
export const FORM_ERROR_HINT = "Введите количество — проверим заявку";

/** Подписи нижней кнопки по состоянию сценария. */
export const CTA_LABELS = {
  sent: "Заявка отправлена",
  sending: "Отправляем…",
  blocked: "Проверить не удалось",
  checking: "Считаем…",
} as const;

/** Подписи под кнопкой: объясняют, почему она выключена или что произойдёт. */
export const CTA_CAPTIONS = {
  sending: "Заявка уходит в песочницу",
  noInstrument: "Выберите бумагу — без неё заявку не проверить",
  qualification: "Нужна квалификация инвестора — заявка не пройдёт",
  profile: "Профиль счёта не получен: квалификация не проверена",
  checking: "Проверяем по свежему стакану",
} as const;

/** Отправленная заявка: номер и подпись статуса — данные поверх словаря. */
export function ctaOrderCaption(orderId: string, status: string): string {
  return `Номер ${orderId} · ${status}`;
}

/** Цена исполнения в песочнице: издержки уже отформатированы в `lib/format`. */
export function ctaSandboxCaption(costs: string): string {
  return `Песочница: ${costs} издержек, на биржу не уходит`;
}

/** Шапка экрана: подписи кнопок и строки счёта. */
export const HEADER_LABELS = {
  back: "Назад",
  book: "Стакан",
  check: "Проверка",
  account: "Счёт",
  accountEmpty: "Счёт не загружен",
} as const;

/**
 * Отказ проверки: причина без чисел и одно действие (ADR-0026). Ключи
 * повторяют `HintBlockedReason`, но тип живёт в домене: словарь не тянет домен
 * наверх, а домен берёт готовые тексты отсюда.
 */
export const BLOCKED_TEXT = {
  profile:
    "Профиль счёта не ответил, поэтому проверить заявку нельзя: без него не понять, что вам можно торговать. Повторите проверку.",
  qualification:
    "Бумага требует подтверждённой квалификации, а её статус не проверен. Заявку не считаем, пока статус не подтвердится.",
} as const;

/** Короткий текст для живой строки: подробное объяснение живёт в листе. */
export const BLOCKED_LINE_TEXT = {
  profile: "Профиль счёта не получен: квалификация не проверена. Расчёт не показываем.",
  qualification: "Бумага недоступна: нужна квалификация инвестора. Расчёт не показываем.",
} as const;

/** Подписи типов счёта: брокерский, ИИС, ИИА. */
export const ACCOUNT_TYPE_LABELS: Record<string, string> = {
  ACCOUNT_TYPE_TINKOFF: "Брокерский счёт",
  ACCOUNT_TYPE_TINKOFF_IIS: "ИИС",
  ACCOUNT_TYPE_TINKOFF_IIA: "ИИА",
};

/** Счёт без известного типа и имени: нейтральная подпись. */
export const ACCOUNT_DEFAULT_LABEL = "Счёт";
