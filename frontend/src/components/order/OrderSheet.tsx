import { type ReactElement, type ReactNode } from "react";

/** Белый лист их экрана: скругление 24 сверху, отступ 16, место под нижнюю кнопку. */
export default function OrderSheet({ children }: { children: ReactNode }): ReactElement {
  return (
    <main className="relative z-10 -mt-10 flex min-h-dvh flex-col rounded-t-sheet bg-base px-sheet pb-cta-room pt-sheet">
      {children}
    </main>
  );
}
