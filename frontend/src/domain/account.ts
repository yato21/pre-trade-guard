import { type Account } from "@/api/types";
import { ACCOUNT_DEFAULT_LABEL, ACCOUNT_TYPE_LABELS } from "@/lib/labels";

export function accountLabel(account: Account): string {
  const mapped = ACCOUNT_TYPE_LABELS[account.type];
  if (mapped) {
    return mapped;
  }
  return account.name && account.name !== account.type ? account.name : ACCOUNT_DEFAULT_LABEL;
}
