import { type ReactElement, type ReactNode, useId } from "react";

interface SectionProps {
  /** Заголовок секции: он же имя региона для диктора. */
  title: string;
  children: ReactNode;
  /** Свой id заголовка: нужен секции, которая связывает с ним ещё разметку. */
  id?: string;
}

/**
 * Общая рамка секции карточки: `section` с заголовком третьего уровня.
 * Разметка одна на все секции, поэтому `aria-labelledby` и `id` живут здесь:
 * тесты и диктор находят регион по имени заголовка.
 */
export default function Section({ title, children, id }: SectionProps): ReactElement {
  const generated = useId();
  const titleId = id ?? generated;

  return (
    <section className="check-card__section" aria-labelledby={titleId}>
      <h3 className="check-card__section-title" id={titleId}>
        {title}
      </h3>
      {children}
    </section>
  );
}
