import type { ReactElement } from "react";

import OrderScreen from "./components/order";

/** Точка входа: экран заявки, повторяющий интерфейс клиента T-Invest. */
export default function App(): ReactElement {
  return <OrderScreen />;
}
