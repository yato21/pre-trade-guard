import { type ReactElement } from "react";

import { CARD_TITLE } from "@/lib/labels";
import { type HintView } from "../hint-view";

interface HeaderProps {
  header: HintView["header"];
  titleId: string;
}

export default function Header({ header, titleId }: HeaderProps): ReactElement {
  return (
    <header className="check-card__header">
      <h2 className="check-card__title" id={titleId}>{CARD_TITLE}</h2>
      <p className="check-card__order num">
        <strong className="check-card__ticker">{header.ticker}</strong>
        <span> · {header.orderEcho}</span>
      </p>
      <p className="check-card__snapshot">
        Данные на <time className="num" dateTime={header.snapshotAt}>{header.snapshotText}</time>
      </p>
    </header>
  );
}
