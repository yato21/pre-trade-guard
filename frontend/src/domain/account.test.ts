import { describe, expect, it } from "vitest";

import { accountLabel } from "./account";

/**
 * Подпись счёта — модуль `domain/account`, а не `domain/order`: тесты переехали
 * сюда в партии 4 чистки, потому что проверяли чужой модуль.
 */
describe("подпись счёта", () => {
  it("заменяет служебный тип брокера человеческой подписью", () => {
    expect(accountLabel({ id: "a", name: "ACCOUNT_TYPE_TINKOFF", type: "ACCOUNT_TYPE_TINKOFF", status: "OPEN" })).toBe(
      "Брокерский счёт",
    );
    expect(accountLabel({ id: "a", name: "Мой счёт", type: "ACCOUNT_TYPE_TINKOFF_IIS", status: "OPEN" })).toBe("ИИС");
  });
});
