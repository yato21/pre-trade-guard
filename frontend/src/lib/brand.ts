/**
 * Цвет и аватар бумаги — из тикера, а не из рукописной карты.
 *
 * API не отдаёт ни логотипов, ни брендовых цветов: `Brand` — это имя, сектор, страна и компания
 * (docs/research/instrument-catalog.md). Прежняя карта на шесть бумаг была обречена быть неполной,
 * поэтому цвет выбирается детерминированно из палитры по хешу тикера: одна и та же бумага всегда
 * получает один и тот же цвет, а новая бумага не требует правки кода (ADR-0030).
 */

/** Пара «фон, затемнение»: те же оттенки, что были в рукописной карте, плюс запас. */
const PALETTE: readonly (readonly [string, string])[] = [
  ["#123a04", "#061800"],
  ["#0b2a5b", "#04142e"],
  ["#3d1f00", "#1a0d00"],
  ["#3a0a2a", "#180411"],
  ["#0a2f45", "#04141f"],
  ["#2b1a4a", "#0d0820"],
  ["#103a2e", "#05170f"],
  ["#3a2a06", "#151002"],
  ["#2a0d0d", "#120404"],
  ["#0d2a3a", "#04101a"],
  ["#1f0d3a", "#0c0518"],
  ["#2f3a0d", "#121604"],
];

/** Нейтральный фон, если тикер пуст: цвет выбирать не из чего. */
const FALLBACK: readonly [string, string] = ["#12233a", "#060d16"];

/**
 * Хеш для выбора цвета: djb2 плюс финализатор (аваланш) из murmur3.
 *
 * Одного djb2 мало: у коротких тикеров вроде `T`, `GAZP`, `LKOH` младшие биты коррелируют, и по
 * палитре из двенадцати цветов они липли в одну корзину. Финализатор перемешивает биты целиком —
 * проверено на списке из тридцати российских тикеров: все двенадцать цветов заняты, в самой
 * населённой корзине пять бумаг (при ожидаемых двух-трёх). Криптостойкость не нужна: важно лишь,
 * что одна и та же бумага всегда получает один и тот же цвет.
 */
function hash(value: string): number {
  let result = 5381;
  for (let index = 0; index < value.length; index += 1) {
    result = (Math.imul(result, 33) + value.charCodeAt(index)) >>> 0;
  }
  result = (result ^ (result >>> 16)) >>> 0;
  result = Math.imul(result, 0x7feb352d) >>> 0;
  result = (result ^ (result >>> 15)) >>> 0;
  result = Math.imul(result, 0x846ca68b) >>> 0;
  return (result ^ (result >>> 16)) >>> 0;
}

export function brandColors(ticker: string): readonly [string, string] {
  const normalized = ticker.trim().toUpperCase();
  if (!normalized) {
    return FALLBACK;
  }
  return PALETTE[hash(normalized) % PALETTE.length];
}

/** Логотип-заглушка: первые две буквы тикера, как в их списке бумаг. */
export function logoText(ticker: string): string {
  return ticker.trim().slice(0, 2).toUpperCase();
}
