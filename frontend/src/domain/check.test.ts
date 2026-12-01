import { describe, expect, it } from "vitest";

import { FLAG_VALUE_LABELS, humanizeKey } from "./check";

/**
 * Ключи `Flag.values`, которые отдаёт бэкенд (`backend/app/checks/flags.py`): часть собирается
 * литералами, часть дописывается в коде (`shareAfter`, `sectorAfter`, `marginRub`, `eventDays`,
 * `statusNormal`). Если бэкенд добавит ключ, а таблица нет — карточка нарисует сырой camelCase
 * («sector After»), как это и было до чистки.
 */
const BACKEND_KEYS = [
  "slippageBps",
  "shareAfter",
  "sectorAfter",
  "sufficiency",
  "marginRub",
  "totalBps",
  "feesBps",
  "noRate",
  "eventDays",
  "statusNormal",
  "levelAfter",
  "levelEstimated",
  "distanceToCallRub",
  "distanceToCallShare",
  "missingFundsRub",
  "thresholdNotSet",
];

describe("подписи значений флагов", () => {
  it("у каждого ключа бэкенда есть русская подпись", () => {
    for (const key of BACKEND_KEYS) {
      expect(FLAG_VALUE_LABELS[key], `нет подписи для ${key}`).toBeTruthy();
      // Подпись не должна оставаться camelCase-ом
      expect(FLAG_VALUE_LABELS[key]).not.toMatch(/[a-z][A-Z]/);
    }
  });

  it("humanizeKey не выдаёт camelCase для известных ключей", () => {
    expect(humanizeKey("sectorAfter")).toBe("Доля сектора после, %");
    expect(humanizeKey("noRate")).toBe("Ставка риска недоступна");
    expect(humanizeKey("eventDays")).toBe("Дней до события");
  });

  it("неизвестный ключ остаётся читаемым запасным путём", () => {
    expect(humanizeKey("someNewFlag")).toBe("some New Flag");
  });
});

describe("маржа C-031", () => {
  it("порог не задан — подпись вместо сырого ключа, и никакого выдуманного числа", () => {
    expect(humanizeKey("thresholdNotSet")).toBe("Порог требования не задан");
    expect(humanizeKey("distanceToCallRub")).toBe("До требования, ₽");
    expect(humanizeKey("missingFundsRub")).toBe("Требуется внести, ₽");
    expect(humanizeKey("levelEstimated")).not.toMatch(/[a-z][A-Z]/);
  });
});
