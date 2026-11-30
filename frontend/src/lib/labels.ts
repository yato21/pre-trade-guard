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

export const ORDER_TYPE_LABELS = Object.fromEntries(
  ORDER_TYPE_OPTIONS.map((option) => [option.value, option.label]),
) as Record<OrderType, string>;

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

/**
 * Постоянные оговорки движка: они верны для каждой заявки и не являются предупреждением.
 *
 * «Вероятность — верхняя граница» следует из того, что очередь не моделируется (ADR-0015),
 * «категория риска не определена» — оценка по наибольшей ставке. Показывать их в списке
 * предупреждений рядом с реальными — шум, поэтому они уходят в сноску под карточкой.
 */
const STANDING_CAVEATS = ["Вероятность исполнения — верхняя граница", "Категория риска клиента не определена"];

export function splitWarnings(warnings: string[]): { warnings: string[]; caveats: string[] } {
  const rest: string[] = [];
  const caveats: string[] = [];
  for (const warning of warnings) {
    if (STANDING_CAVEATS.some((marker) => warning.startsWith(marker))) {
      caveats.push(warning);
    } else {
      rest.push(warning);
    }
  }
  return { warnings: rest, caveats };
}

export const CARD_SECTIONS = {
  execution: "Исполнение",
  is: "Разложение IS",
  flags: "Проверки",
  alternative: "Альтернатива",
  narrative: "Что это значит",
  dividends: "Дивиденды",
  investigation: "Что могло повлиять",
  warnings: "Предупреждения",
} as const;

/** Отказ и сбой проверки: заголовки карточки и подпись единственного действия. */
export const CHECK_BLOCKED_TITLE = "Проверка не выполнена";
export const CHECK_ERROR_TITLE = "Проверка не удалась";
export const CHECK_RETRY_ACTION = "Повторить проверку";

/** Подпись под кнопкой, когда форма собрана не полностью. */
export const FORM_ERROR_HINT = "Введите количество — проверим заявку";

/** Подписи нижней кнопки по состоянию сценария. */
export const CTA_LABELS = {
  // Проверка не удалась, но заявку не блокируем: пользователь видит, что уйдёт без проверки.
  withoutCheck: "Купить без проверки",
  sent: "Заявка отправлена",
  sending: "Отправляем…",
  blocked: "Проверить не удалось",
  error: "Проверить ещё раз",
  checking: "Считаем…",
} as const;

/** Подписи под кнопкой: объясняют, почему она выключена или что произойдёт. */
export const CTA_CAPTIONS = {
  withoutCheck: "Проверка не удалась: заявку перепроверит брокер.",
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
