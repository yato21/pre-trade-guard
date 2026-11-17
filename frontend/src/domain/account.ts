import type { Account } from "../api/types";

const ACCOUNT_LABELS: Record<string, string> = {
  ACCOUNT_TYPE_TINKOFF: "Брокерский счёт",
  ACCOUNT_TYPE_TINKOFF_IIS: "ИИС",
  ACCOUNT_TYPE_TINKOFF_IIA: "ИИА",
};

export function accountLabel(account: Account): string {
  const mapped = ACCOUNT_LABELS[account.type];
  if (mapped) {
    return mapped;
  }
  return account.name && account.name !== account.type ? account.name : "Счёт";
}
