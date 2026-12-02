import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { BLOCKED_TEXT } from "@/domain/hint";
import { type CheckResponse } from "@/api/types";
import { checkFixture, checkWithAnomaly, checkWithDividend } from "@/test/fixtures/check";
import { hintScenarios, type HintScenarioName } from "@/test/fixtures/hint-scenarios";
import HintCard, { type HintCardProps } from "./HintCard";

function renderCard(overrides: Partial<HintCardProps> = {}) {
  const onApplyAlternative = vi.fn();
  const view = render(
    <HintCard check={checkFixture} onApplyAlternative={onApplyAlternative} {...overrides} />,
  );
  return { ...view, onApplyAlternative };
}

function renderScenario(name: HintScenarioName, overrides: Partial<HintCardProps> = {}) {
  const scenario = hintScenarios[name];
  const onApplyAlternative = vi.fn();
  const view = render(
    <HintCard
      check={scenario.check}
      narrative={scenario.narrative}
      investigation={scenario.investigation}
      onApplyAlternative={onApplyAlternative}
      {...overrides}
    />,
  );
  return { ...view, scenario, onApplyAlternative };
}

function marginRow(): HTMLElement {
  const row = screen.getByText("Маржа").closest(".check-card__risk-row");
  if (!row) throw new Error("Строка маржи не найдена");
  return row as HTMLElement;
}

describe("HintCard: четыре ответа и шапка", () => {
  it("сохраняет порядок вопросов и эхо заявки", () => {
    const { container } = renderScenario("normal");

    expect(screen.getByRole("heading", { level: 2, name: "Последствия заявки" })).toBeInTheDocument();
    expect(container.querySelector(".check-card__header")).toHaveTextContent(
      "SBER · Покупка · 100 лотов · лимит 300,20 ₽",
    );
    expect(container.querySelector("time")).toHaveAttribute("datetime", hintScenarios.normal.check.snapshotAt);
    expect(screen.getAllByRole("heading", { level: 3 }).slice(0, 4).map((heading) => heading.textContent)).toEqual([
      "Полные издержки",
      "Исполнение сейчас",
      "Риски после сделки",
      "Другой вариант · лимит",
    ]);
    expect(within(screen.getByRole("region", { name: "Полные издержки" })).getByText("75,45 ₽")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Полные издержки" })).toHaveTextContent("Стоимость заявки 300 200 ₽");
    expect(within(screen.getByRole("region", { name: "Исполнение сейчас" })).getByText("100 лотов из 100 лотов")).toBeInTheDocument();
  });

  it("не выдаёт нулевое исполнение за среднюю и крайнюю цену", () => {
    renderCard({
      check: {
        ...checkFixture,
        execution: {
          ...checkFixture.execution,
          asIs: { ...checkFixture.execution.asIs, filledLots: 0, coverage: 0, vwap: "88", worstPrice: "88", status: "queued", remainingLots: 500 },
        },
      },
    });

    const region = screen.getByRole("region", { name: "Исполнение сейчас" });
    expect(region).toHaveTextContent("в очередь");
    expect(region).toHaveTextContent("Заявка останется в очереди");
    expect(region).toHaveTextContent("Лимит");
    expect(region).not.toHaveTextContent("Средняя цена");
    expect(region).not.toHaveTextContent("Крайняя цена");
  });
});

describe("HintCard: одна мысль о марже", () => {
  it("обычное: с запасом и расстояние в рублях, без конкурирующих шкал", () => {
    renderScenario("normal");

    expect(marginRow()).toHaveTextContent("с запасом");
    expect(marginRow()).toHaveTextContent("До требования 240 000 ₽");
    expect(marginRow()).toHaveTextContent("оценка");
    expect(screen.queryByText("Покрытие ГО")).not.toBeInTheDocument();
    expect(screen.queryByText("Уровень достаточности")).not.toBeInTheDocument();
    expect(screen.queryByText("До требования", { exact: true })).not.toBeInTheDocument();
    expect(screen.queryByText(/3[,.]20/)).not.toBeInTheDocument();
    expect(screen.queryByText("5,00")).not.toBeInTheDocument();
  });

  it("порог: близко к порогу, сумма остаётся, info не имеет восклицательного знака", () => {
    const { container } = renderScenario("threshold");

    expect(marginRow()).toHaveTextContent("близко к порогу");
    expect(marginRow()).toHaveTextContent("До требования 42 000 ₽");
    const info = [...container.querySelectorAll(".check-card__status--info")];
    expect(info.length).toBeGreaterThan(0);
    for (const status of info) {
      expect(status).toHaveTextContent("i");
      expect(status).not.toHaveTextContent("!");
      expect(status.querySelector(".check-card__status-sign")).toHaveTextContent("i");
    }
  });

  it("критическое: требование и сумма к внесению важнее спокойного backend severity", () => {
    const { scenario } = renderScenario("critical");

    expect(marginRow()).toHaveTextContent("требование о внесении");
    expect(marginRow()).toHaveTextContent("Требуется внести 18 000 ₽");
    expect(screen.getByRole("region", { name: "Риски после сделки" })).toHaveTextContent("критично");
    expect(screen.getByRole("region", { name: "Исполнение сейчас" })).toHaveTextContent("60 лотов из 100 лотов");
    expect(screen.getByRole("region", { name: "Исполнение сейчас" })).toHaveTextContent("40 лотов останется в заявке");
    expect(screen.getByRole("region", { name: "Риски после сделки" })).toHaveTextContent("Движение цены");
    expect(scenario.check.flags.find((flag) => flag.id === "margin")?.severity).toBe("warning");
  });

  it("требование повышает общий статус даже при ok у флага, а нулевое расстояние не считается запасом", () => {
    const check = structuredClone(hintScenarios.normal.check);
    check.flags = check.flags.map((flag) => flag.id === "margin"
      ? { ...flag, severity: "ok" as const, values: { sufficiency: 3, distanceToCallRub: 0, missingFundsRub: 0 } }
      : flag);
    renderCard({ check });

    expect(marginRow()).toHaveTextContent("требование о внесении");
    expect(marginRow()).toHaveTextContent("До требования 0 ₽");
    expect(screen.getByRole("region", { name: "Риски после сделки" })).toHaveTextContent("критично");
  });

  it("конфликт полей: требование главнее, а незаданный порог остаётся в пояснении", () => {
    const check = structuredClone(hintScenarios.normal.check);
    check.flags = check.flags.map((flag) => flag.id === "margin"
      ? { ...flag, values: { sufficiency: 3, thresholdNotSet: 1, missingFundsRub: 5000, distanceToCallRub: -5000 } }
      : flag);
    renderCard({ check });

    expect(marginRow()).toHaveTextContent("требование о внесении");
    expect(marginRow()).toHaveTextContent("Требуется внести 5 000 ₽");
    expect(marginRow()).toHaveTextContent("порог не задан");
    expect(screen.getByRole("region", { name: "Риски после сделки" })).toHaveTextContent("критично");
  });

  it("счёт без порога: порог не задан, ГО и причина видны, ложной нормы нет", () => {
    renderScenario("sandbox");

    expect(marginRow()).toHaveTextContent("порог не задан");
    expect(marginRow()).toHaveTextContent("ГО по заявке 60 020 ₽");
    expect(marginRow()).toHaveTextContent("начальная маржа счёта нулевая");
    expect(screen.queryByText(/не требуется/)).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Риски после сделки" })).toHaveTextContent("внимание");
    expect(screen.getByRole("region", { name: "Риски после сделки" })).not.toHaveTextContent("✓ норма");
  });

  it("без риск-ставки сохраняет известное расстояние и причину отсутствия покрытия", () => {
    const check = structuredClone(hintScenarios.normal.check);
    check.flags = check.flags.map((flag) => flag.id === "margin"
      ? {
          ...flag,
          severity: "info" as const,
          estimated: true,
          values: { noRate: 1, distanceToCallRub: 90000, distanceToCallShare: 0.9 },
        }
      : flag);
    renderCard({ check });

    expect(marginRow()).toHaveTextContent("близко к порогу");
    expect(marginRow()).toHaveTextContent("нет риск-ставки по бумаге");
    expect(marginRow()).toHaveTextContent("До требования 90 000 ₽");
  });

  it("отсутствующий флаг и пустой список проверок не превращаются в норму", () => {
    renderCard({ check: { ...checkFixture, flags: [] } });

    const region = screen.getByRole("region", { name: "Риски после сделки" });
    expect(region).toHaveTextContent("Проверки рисков");
    expect(region).toHaveTextContent("не получено");
    expect(marginRow()).toHaveTextContent("не проверено");
    expect(region).not.toHaveTextContent("✓ норма");
  });
});

describe("HintCard: альтернатива и события", () => {
  it("сохраняет применение альтернативы, но не показывает некаллиброванную вероятность", async () => {
    const user = userEvent.setup();
    const { onApplyAlternative } = renderCard();
    const region = screen.getByRole("region", { name: "Другой вариант · лимит" });

    expect(region).toHaveTextContent("87,60 ₽");
    expect(region).toHaveTextContent("40 лотов");
    expect(region).toHaveTextContent("до цены 180 лотов");
    expect(region).not.toHaveTextContent("Вероятность");
    expect(region).not.toHaveTextContent("Ожидаемая стоимость");
    expect(region).not.toHaveTextContent("Разница с текущим исполнением");
    await user.click(within(region).getByRole("button", { name: "Применить" }));
    expect(onApplyAlternative).toHaveBeenCalledWith("87.6");
  });

  it("блокирует применение и честно показывает отсутствие альтернативы", () => {
    const { rerender, onApplyAlternative } = renderCard({ applying: true });
    expect(screen.getByRole("button", { name: "Применить" })).toBeDisabled();

    rerender(<HintCard check={{ ...checkFixture, alternative: null }} onApplyAlternative={onApplyAlternative} />);
    const region = screen.getByRole("region", { name: "Другой вариант · лимит" });
    expect(region).toHaveTextContent("Альтернативная цена не рассчитана");
    expect(region).not.toHaveTextContent(/\d/);
    expect(within(region).queryByRole("button")).not.toBeInTheDocument();
  });

  it("показывает усечение глубины и дивиденд строкой риска без отдельной секции", () => {
    const alternative = checkFixture.alternative;
    if (!alternative) throw new Error("Нужна альтернатива");
    const { rerender, onApplyAlternative } = renderCard({
      check: { ...checkWithDividend, alternative: { ...alternative, depthTruncated: true } },
    });

    expect(screen.getByText(/видна не вся глубина/)).toBeInTheDocument();
    expect(screen.getByText("Дивиденд на акцию").closest(".check-card__risk-row")).toHaveTextContent("535 ₽");
    expect(screen.queryByRole("region", { name: "Дивиденды" })).not.toBeInTheDocument();

    rerender(<HintCard check={{ ...checkFixture, dividends: { checked: false, nearest: null } }} onApplyAlternative={onApplyAlternative} />);
    expect(screen.getByText("Дивиденды").closest(".check-card__risk-row")).toHaveTextContent("не проверено");
  });

  it("не повторяет служебные warnings, а ошибку журнала оставляет видимой", () => {
    renderCard({ journalError: "Шаг не записан" });

    expect(screen.queryByText(checkFixture.warnings[0])).not.toBeInTheDocument();
    expect(screen.getByText("Шаг не записан")).toBeInTheDocument();
  });
});

describe("HintCard: тексты модели", () => {
  it("основной текст есть всегда, включая ожидание и его отсутствие", () => {
    const { rerender, onApplyAlternative } = renderCard({ narrative: null, narrativeLoading: true });
    expect(screen.getByRole("region", { name: "Что это значит" })).toHaveTextContent("Текст готовится");

    rerender(<HintCard check={checkFixture} narrative={null} narrativeLoading={false} onApplyAlternative={onApplyAlternative} />);
    expect(screen.getByRole("region", { name: "Что это значит" })).toHaveTextContent("Пояснение ещё не получено");

    const partial = { contractVersion: 1, requestId: "n-1", text: "Часть ответа", degraded: false, sources: [] };
    rerender(<HintCard check={checkFixture} narrative={partial} narrativeLoading onApplyAlternative={onApplyAlternative} />);
    expect(screen.getByText("Часть ответа")).toBeInTheDocument();
    expect(screen.queryByText("Текст готовится...")).not.toBeInTheDocument();
  });

  it("деградация показывает оба запасных текста и причины", () => {
    const { scenario } = renderScenario("degraded");

    expect(screen.getByText(scenario.narrative.text)).toBeInTheDocument();
    expect(screen.getByText(scenario.investigation?.text ?? "")).toBeInTheDocument();
    expect(screen.getByText(/модель не ответила/)).toBeInTheDocument();
    expect(screen.getByText(/в ответе модели были числа/)).toBeInTheDocument();
  });

  it("причинный текст существует только при аномалии и переводит источники на русский", () => {
    const answer = {
      contractVersion: 1,
      requestId: "i-1",
      anomalies: checkWithAnomaly.anomalies,
      facts: [{ tool: "invest_get_share_dividends", at: "2026-11-17T12:50:00Z", arguments: {}, summary: "raw summary" }],
      text: "Дивидендная отсечка через два дня.",
      degraded: false,
      sources: [{ tool: "invest_get_share_dividends", at: "2026-11-17T12:50:00Z", cached: false, error: false }],
    };
    const { rerender, onApplyAlternative } = renderCard({ investigationLoading: true });
    expect(screen.queryByRole("region", { name: "Что могло повлиять" })).not.toBeInTheDocument();

    rerender(<HintCard check={checkWithAnomaly} investigation={null} investigationLoading onApplyAlternative={onApplyAlternative} />);
    expect(screen.getByRole("region", { name: "Что могло повлиять" })).toHaveTextContent("Расследование идёт");

    rerender(<HintCard check={checkWithAnomaly} investigation={answer} investigationLoading={false} onApplyAlternative={onApplyAlternative} />);
    const region = screen.getByRole("region", { name: "Что могло повлиять" });
    expect(region).toHaveTextContent("Дивидендная отсечка через два дня");
    expect(region).toHaveTextContent("Проверено: дивиденды");
    expect(region).not.toHaveTextContent("invest_get_share_dividends");
    expect(region).not.toHaveTextContent("raw summary");
  });

  it("пустое расследование не выдумывает причину", () => {
    const empty = {
      contractVersion: 1,
      requestId: "i-2",
      anomalies: [],
      facts: [],
      text: "",
      degraded: true,
      reason: "timeout",
      sources: [],
    };
    renderCard({ check: checkWithAnomaly, investigation: empty });

    expect(screen.getByRole("region", { name: "Что могло повлиять" })).toHaveTextContent("Расследование не завершено");
  });
});

describe("HintCard: отказ проверки", () => {
  const blocked = (message: string, onRetry = vi.fn()) => ({
    title: "Проверка не выполнена",
    message,
    actionLabel: "Повторить проверку",
    onRetry,
  });

  it("показывает причину без чисел и одно действие", async () => {
    const onRetry = vi.fn();
    render(<HintCard check={null} blocked={blocked(BLOCKED_TEXT.profile, onRetry)} />);

    expect(screen.queryByText(/%/)).toBeNull();
    expect(screen.queryByText(/₽/)).toBeNull();
    const buttons = screen.getAllByRole("button");
    expect(buttons).toHaveLength(1);
    await userEvent.click(buttons[0]);
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("различает квалификацию и не рисует пустую карточку без данных", () => {
    const { container } = render(<HintCard check={null} />);
    expect(container).toBeEmptyDOMElement();

    render(<HintCard check={null} blocked={blocked(BLOCKED_TEXT.qualification)} />);
    expect(screen.getByText(/требует подтверждённой квалификации/)).toBeInTheDocument();
    expect(screen.queryByText(/Профиль счёта не ответил/)).toBeNull();
  });
});

describe("HintCard: факты не теряются и не пересчитываются интерфейсом", () => {
  function checkWithEventAndCosts(): CheckResponse {
    const check = structuredClone(hintScenarios.normal.check);
    const costs = check.flags.find((flag) => flag.id === "costs");
    if (!costs) throw new Error("Флаг издержек не найден");
    costs.severity = "warning";
    costs.values = { ...costs.values, totalBps: 40, eventDays: 3 };
    return check;
  }

  it("близкое событие не отменяет статус издержек и остаётся отдельной строкой риска", () => {
    render(<HintCard check={checkWithEventAndCosts()} />);

    const costs = screen.getByRole("region", { name: "Полные издержки" });
    expect(costs).toHaveTextContent("высокие");
    expect(screen.getByRole("region", { name: "Риски после сделки" })).toHaveTextContent("Событие");
    expect(screen.getByRole("region", { name: "Риски после сделки" })).toHaveTextContent("через 3 дня");
  });

  it("судьбу заявки определяет ответ проверки, даже если она расходится с числом лотов", () => {
    const check = structuredClone(hintScenarios.normal.check);
    check.execution.asIs = { ...check.execution.asIs, filledLots: 100, status: "queued", remainingLots: 0 };

    render(<HintCard check={check} />);

    const execution = screen.getByRole("region", { name: "Исполнение сейчас" });
    expect(execution).toHaveTextContent("в очередь");
    expect(execution).not.toHaveTextContent("полностью");
  });

  it("предупреждение по марже остаётся предупреждением, а не критическим требованием", () => {
    const check = structuredClone(hintScenarios.normal.check);
    const margin = check.flags.find((flag) => flag.id === "margin");
    if (!margin) throw new Error("Флаг маржи не найден");
    margin.severity = "warning";
    margin.values = { ...margin.values, levelAfter: 1.2, distanceToCallRub: 30000 };

    const { container } = render(<HintCard check={check} />);

    expect(marginRow()).toHaveTextContent("близко к порогу");
    expect(marginRow().querySelector(".check-card__risk-detail--critical")).toBeNull();
    expect(marginRow().querySelector(".check-card__risk-detail--warning")).not.toBeNull();
    expect(container.querySelector(".check-card__status--critical")).toBeNull();
  });

  it("внимание по марже остаётся вниманием и читается словом", () => {
    renderScenario("threshold");

    expect(marginRow()).toHaveTextContent("внимание");
    expect(marginRow().querySelector(".check-card__risk-detail--info")).not.toBeNull();
    expect(marginRow().querySelector(".check-card__risk-detail--critical")).toBeNull();
  });

  it("критическое требование по марже читается словом, а не только цветом", () => {
    renderScenario("critical");

    expect(marginRow()).toHaveTextContent("критично");
    expect(marginRow()).toHaveTextContent("требование о внесении");
  });
});

describe("HintCard: статус исполнения берётся из ответа как есть", () => {
  it("пропавший статус читается как «не получено» и не превращается в исполнение", () => {
    const check = structuredClone(hintScenarios.normal.check);
    // Контракт требует status, но старый ответ мог прийти без него: интерфейс не достраивает судьбу.
    delete (check.execution.asIs as unknown as { status?: string }).status;

    render(<HintCard check={check} />);

    const execution = screen.getByRole("region", { name: "Исполнение сейчас" });
    expect(execution).toHaveTextContent("не получено");
    expect(execution).toHaveTextContent("Судьба заявки не пришла в ответе: показываем только пришедшие числа");
    expect(execution).not.toHaveTextContent("полностью");
    expect(execution).not.toHaveTextContent("в очередь");
  });
});

describe("HintCard: маржа без данных говорит причину", () => {
  it("нет достаточности и уровня — «не рассчитана» с нулевой начальной маржой", () => {
    const check = structuredClone(hintScenarios.normal.check);
    const margin = check.flags.find((flag) => flag.id === "margin");
    if (!margin) throw new Error("Флаг маржи не найден");
    margin.values = { marginRub: 60020 };
    render(<HintCard check={check} />);

    expect(marginRow()).toHaveTextContent("не рассчитана");
    expect(marginRow()).toHaveTextContent("начальная маржа счёта нулевая");
  });

  it("нет риск-ставки — причина называется по ставке", () => {
    const check = structuredClone(hintScenarios.normal.check);
    const margin = check.flags.find((flag) => flag.id === "margin");
    if (!margin) throw new Error("Флаг маржи не найден");
    margin.values = { noRate: 1 };

    render(<HintCard check={check} />);

    expect(marginRow()).toHaveTextContent("не рассчитана");
    expect(marginRow()).toHaveTextContent("нет риск-ставки по бумаге");
  });
});

describe("HintCard: доля больше портфеля читается словами", () => {
  it("пятизначный процент не печатается: строка говорит «больше портфеля» и во сколько раз", () => {
    const check = structuredClone(hintScenarios.normal.check);
    const concentration = check.flags.find((flag) => flag.id === "concentration");
    if (!concentration) throw new Error("Флаг концентрации не найден");
    concentration.severity = "warning";
    concentration.values = { shareAfter: 44224.7, sectorAfter: 44224.7 };

    render(<HintCard check={check} />);

    const risks = screen.getByRole("region", { name: "Риски после сделки" });
    expect(risks).toHaveTextContent("больше портфеля");
    expect(risks).not.toHaveTextContent("44224");
    expect(risks).toHaveTextContent("в 442,2 раза");
  });
});
