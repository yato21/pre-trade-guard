import { type CheckResponse, type InstrumentCard } from "@/api/types";

/**
 * View-модель бумаги на экране заявки: имя, тикер для аватара, цена, валюта и
 * размер лота. Живёт в фиче `order`, потому что нужна только ей (ADR-0029).
 */
export interface InstrumentView {
  ticker: string;
  /** Имя бумаги: приходит из карточки каталога, а не из тикера (ADR-0030). */
  name: string;
  price: string | null;
  /** Валюта бумаги: знак цены в шапке заявки (`currencySign`). */
  currency: string;
  lotSize: number | null;
}

/**
 * Ответ проверки относится к выбранной бумаге?
 *
 * После смены бумаги в состоянии экрана ещё живёт ответ по прежней: живая проверка
 * приходит через 400 мс. Пока это так, цену середины брать нельзя — иначе шапка и
 * сумма заявки показывают цифры чужой бумаги (SBER за 300 ₽ вместо GAZP за 130 ₽),
 * а гвард существует ровно для честных чисел.
 *
 * Правило одно на всю фичу: его применяет и `instrumentView` для шапки, и
 * `OrderScreen` перед передачей ответа в лист — чтобы чужие числа и текст не могли
 * просочиться ни через один путь отрисовки (C-024).
 */
export function checkBelongsToCard(check: CheckResponse | null, card: InstrumentCard | null): boolean {
  if (!check || !card) {
    return false;
  }
  // Тикер и режим торгов однозначно называют бумагу, а uid — нет: каталог отдаёт
  // GUID инструмента, а проверка возвращает `TICKER_CLASSCODE` (SBER_TQBR). Сравнение
  // uid первым отбрасывало живой ответ, и лист оставался пустым при живых числах в
  // строке. Поэтому uid — только запасной путь, когда тикера или режима нет.
  const checkTicker = check.instrument.ticker.trim().toUpperCase();
  const cardTicker = card.ticker.trim().toUpperCase();
  if (checkTicker && cardTicker) {
    if (checkTicker !== cardTicker) {
      return false;
    }
    const checkClass = check.instrument.classCode.trim().toUpperCase();
    const cardClass = card.classCode.trim().toUpperCase();
    return !checkClass || !cardClass || checkClass === cardClass;
  }
  const checkUid = check.instrument.instrumentUid.trim();
  const cardUid = card.instrumentUid.trim();
  return Boolean(checkUid && cardUid && checkUid === cardUid);
}

/**
 * Собрать вид бумаги из карточки выбранной бумаги и ответа проверки.
 *
 * Имя, тикер, лот и валюта даёт карточка каталога — она же закрывает долг C-023:
 * экран знает лот до первой проверки, поэтому ввод в лотах и сумма заявки работают
 * без `/check`. Цена приходит только из проверки и только если проверка про эту
 * бумагу; иначе цены нет, и это честнее, чем показать чужую.
 */
export function instrumentView(
  card: InstrumentCard | null,
  check: CheckResponse | null,
): InstrumentView {
  const current = checkBelongsToCard(check, card);
  return {
    ticker: card?.ticker ?? check?.instrument.ticker ?? "",
    name: card?.name ?? "",
    price: current ? (check?.book.mid ?? null) : null,
    // Лот и валюта — из карточки выбранной бумаги: она одна знает их до первой
    // проверки, а ответ проверки остаётся запасным источником.
    currency: card?.currency ?? check?.instrument.priceCurrency ?? "rub",
    lotSize: card?.lotSize ?? check?.instrument.lotSize ?? null,
  };
}
