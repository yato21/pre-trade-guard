import { type Account, type CheckResponse, type InstrumentCard, type InstrumentSummary } from "@/api/types";

import { checkFixture } from "./check";

/**
 * Бумаги, карточки и счёт для тестов фронтенда: один источник на App, OrderScreen,
 * InstrumentPicker и instrument. Раньше SBER/SBER_CARD повторялись в трёх файлах, а
 * `checkFor` жил только в OrderScreen.test.tsx (партия 4 чистки).
 */

export const ACCOUNT: Account = {
  id: "acc-1",
  name: "Брокерский",
  type: "BROKER",
  status: "OPEN",
};

export const SBER: InstrumentSummary = {
  ticker: "SBER",
  classCode: "TQBR",
  instrumentUid: "uid-sber",
  name: "Сбербанк",
  kind: "share",
  lotSize: 10,
  currency: "RUB",
  forQualInvestor: false,
  weekend: false,
};

export const GAZP: InstrumentSummary = {
  ticker: "GAZP",
  classCode: "TQBR",
  instrumentUid: "uid-gazp",
  name: "Газпром",
  kind: "share",
  lotSize: 1,
  currency: "RUB",
  forQualInvestor: false,
  weekend: false,
};

/** Квалификационная бумага с необязательными признаками: лотность не пришла из поиска. */
export const QUIK: InstrumentSummary = {
  ticker: "QUIK",
  classCode: "TQTF",
  instrumentUid: "uid-quik",
  name: "Квалифицированный фонд",
  kind: "etf",
  lotSize: null,
  currency: "RUB",
  forQualInvestor: true,
  weekend: true,
};

export const SBER_CARD: InstrumentCard = {
  ticker: "SBER",
  classCode: "TQBR",
  instrumentUid: "uid-sber",
  name: "Сбербанк",
  kind: "share",
  lotSize: 10,
  tickSize: "0.01",
  currency: "RUB",
  tradingStatus: "SECURITY_TRADING_STATUS_NORMAL_TRADING",
  apiTradeAvailable: true,
  forQualInvestor: false,
  weekend: false,
};

export const GAZP_CARD: InstrumentCard = {
  ...SBER_CARD,
  ticker: "GAZP",
  instrumentUid: "uid-gazp",
  name: "Газпром",
  lotSize: 1,
};

/**
 * Ответ проверки по выбранной бумаге: сервер отвечает про ту бумагу, которую проверил.
 * В тестах выбрана SBER, поэтому и проверка про SBER — иначе экран (правильно) не
 * показывает цену чужой бумаги, и сумма заявки не считается.
 */
export const checkFor = (
  card: InstrumentCard,
  overrides: Partial<CheckResponse> = {},
): CheckResponse => {
  const base = { ...checkFixture, ...overrides };
  return {
    ...base,
    instrument: {
      ...base.instrument,
      ticker: card.ticker,
      classCode: card.classCode,
      instrumentUid: card.instrumentUid,
    },
  };
};
