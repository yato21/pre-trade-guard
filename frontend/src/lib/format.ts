/**
 * Форматтеры, которыми пользуются несколько фич.
 *
 * Общий код живёт здесь, а не во внутренностях фичи: `order` и `hint` показывают лоты
 * одинаково, и до этого модуля `order` тянул `formatLots` из `components/hint/format.ts`
 * в обход публичного API карточки. Правило структуры — ADR-0028.
 */

/** Лоты с правильным склонением: 1 лот, 2 лота, 5 лотов, 11 лотов, 21 лот. */
export function formatLots(quantity: number): string {
  const absolute = Math.abs(quantity);
  const lastDigit = absolute % 10;
  const lastTwoDigits = absolute % 100;
  if (lastDigit === 1 && lastTwoDigits !== 11) {
    return `${quantity} лот`;
  }
  if (lastDigit >= 2 && lastDigit <= 4 && (lastTwoDigits < 12 || lastTwoDigits > 14)) {
    return `${quantity} лота`;
  }
  return `${quantity} лотов`;
}
