/**
 * C-034 T-001: `status = none` удалён из контракта — фронтовый тип не должен его принимать.
 *
 * Проверка компилятором, а не тестом: пока `none` есть в union, присваивание ниже законно и
 * `@ts-expect-error` не используется — `tsc` падает с TS2578. После удаления `none` строка
 * становится ошибкой, директива гасит её, `tsc` проходит. Рантайм-кода здесь нет.
 */
import type { AsIsExecution } from "./types";

// @ts-expect-error "none" удалён из контракта C-034
export const deadStatus: AsIsExecution["status"] = "none";
