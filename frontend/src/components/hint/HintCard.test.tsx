import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CheckResponse } from "../../api/types";
import { BLOCKED_TEXT } from "../../domain/hint";
import { checkFixture, checkWithAnomaly, checkWithDividend } from "../../test/fixtures/check";

import HintCard, { type HintCardProps } from "./HintCard";

function renderCard(overrides: Partial<HintCardProps> = {}) {
  const onApplyAlternative = vi.fn();
  const view = render(
    <HintCard
      check={checkFixture}
      onApplyAlternative={onApplyAlternative}
      {...overrides}
    />,
  );
  return { ...view, onApplyAlternative };
}

afterEach(cleanup);

describe("HintCard", () => {
  it("показывает тикер, параметры заявки и локальное время снимка", () => {
    const { container } = renderCard();

    expect(
      screen.getByRole("heading", { level: 2, name: "Последствия заявки" }),
    ).toBeInTheDocument();
    expect(screen.getByText("RNFT")).toBeInTheDocument();
    expect(screen.getByText("TQBR")).toBeInTheDocument();
    expect(screen.getByText("Покупка")).toBeInTheDocument();
    expect(screen.getByText("500 лотов")).toBeInTheDocument();
    expect(screen.getByText("Лимитная")).toBeInTheDocument();
    expect(screen.getByText("Предел")).toBeInTheDocument();
    expect(screen.getByText("88 ₽")).toBeInTheDocument();

    const snapshot = container.querySelector("time");
    expect(snapshot).not.toBeNull();
    expect(snapshot).toHaveAttribute("datetime", checkFixture.snapshotAt);
    expect(snapshot?.textContent ?? "").toMatch(/\d{2}\.\d{2}\.\d{4}/);
    expect(screen.getByText(/Снимок:/)).toBeInTheDocument();
  });

  it("показывает исполнение из ответа /check", () => {
    renderCard();

    const region = screen.getByRole("region", { name: "Исполнение" });
    expect(
      within(region)
        .getAllByRole("term")
        .map((term) => term.textContent),
    ).toEqual([
      "VWAP",
      "Проскальзывание",
      "Худшая цена",
      "Покрытие стакана",
      "Заполнено, лотов",
    ]);
    expect(within(region).getByText("87.9")).toBeInTheDocument();
    expect(within(region).getByText("31.39")).toBeInTheDocument();
    expect(within(region).getByText("88")).toBeInTheDocument();
    expect(within(region).getByText("100,0 %")).toBeInTheDocument();
    expect(within(region).getByText("500")).toBeInTheDocument();
  });

  it("показывает разложение IS и итог в рублях", () => {
    renderCard();

    const region = screen.getByRole("region", { name: "Разложение IS" });
    expect(
      within(region)
        .getAllByRole("term")
        .map((term) => term.textContent),
    ).toEqual([
      "Задержка",
      "Влияние",
      "Неисполненная часть",
      "Комиссии",
      "Итог",
    ]);
    expect(within(region).getByText("2.85")).toBeInTheDocument();
    expect(within(region).getByText("28.53")).toBeInTheDocument();
    expect(within(region).getByText("0")).toBeInTheDocument();
    expect(within(region).getByText("2.82")).toBeInTheDocument();
    expect(within(region).getByText("34.2")).toBeInTheDocument();
    expect(within(region).getByText("1498.65")).toBeInTheDocument();
  });

  it("рисует пять флагов в порядке спеки и различает severity словом и значком", () => {
    renderCard({
      check: {
        ...checkFixture,
        flags: [...checkFixture.flags].reverse(),
      },
    });

    const region = screen.getByRole("region", { name: "Проверки" });
    expect(
      within(region)
        .getAllByRole("heading", { level: 4 })
        .map((heading) => heading.textContent),
    ).toEqual([
      "Проскальзывание",
      "Концентрация",
      "Запас под ГО",
      "Затраты и события",
      "Право на сделку",
    ]);

    const flags = within(region).getAllByRole("article");
    expect(flags).toHaveLength(5);
    expect(within(flags[0]).getByText("внимание")).toBeInTheDocument();
    expect(within(flags[0]).getByText("!")).toBeInTheDocument();
    expect(within(flags[1]).getByText("к сведению")).toBeInTheDocument();
    expect(within(flags[1]).getByText("i")).toBeInTheDocument();
    expect(within(flags[2]).getByText("ок")).toBeInTheDocument();
    expect(within(flags[2]).getByText("✓")).toBeInTheDocument();
    expect(within(flags[3]).getByText("ок")).toBeInTheDocument();
    expect(within(flags[4]).getByText("к сведению")).toBeInTheDocument();

    expect(within(region).getAllByText("внимание")).toHaveLength(1);
    expect(within(region).getAllByText("к сведению")).toHaveLength(2);
    expect(within(region).getAllByText("ок")).toHaveLength(2);
  });

  it("показывает message, values и метку оценки каждого флага", () => {
    renderCard();

    const region = screen.getByRole("region", { name: "Проверки" });
    const slippage = within(region)
      .getByRole("heading", { name: "Проскальзывание" })
      .closest("article");
    expect(slippage).not.toBeNull();
    expect(
      within(slippage as HTMLElement).getByText(
        /Проскальзывание 31\.39 б\.п\./,
      ),
    ).toBeInTheDocument();
    expect(
      within(slippage as HTMLElement).getByText("Проскальзывание, б.п."),
    ).toBeInTheDocument();
    expect(
      within(slippage as HTMLElement).getByText("31.39"),
    ).toBeInTheDocument();

    const concentration = within(region)
      .getByRole("heading", { name: "Концентрация" })
      .closest("article");
    expect(concentration).not.toBeNull();
    expect(
      within(concentration as HTMLElement).getByText("оценка"),
    ).toBeInTheDocument();
  });

  it("показывает альтернативу и вызывает onApplyAlternative с её ценой", async () => {
    const user = userEvent.setup();
    const { onApplyAlternative } = renderCard();

    const region = screen.getByRole("region", { name: "Альтернатива" });
    expect(
      within(region)
        .getAllByRole("term")
        .map((term) => term.textContent),
    ).toEqual([
      "Цена",
      "Ожидаемая стоимость",
      "Разница с текущим исполнением",
      "Перед тобой в очереди",
      "До цены рынку пройти",
    ]);
    // ADR-0005: вероятность не выводится числом, пока не откалибрована (C-007)
    expect(within(region).queryByText(/Вероятность/)).not.toBeInTheDocument();
    expect(within(region).queryByText("62%")).not.toBeInTheDocument();
    expect(within(region).getByText("87.6")).toBeInTheDocument();
    expect(within(region).getByText("12.4")).toBeInTheDocument();
    expect(within(region).getByText("18.99")).toBeInTheDocument();
    // C-013: факты стакана — снимок, а не оценка исполнения
    expect(within(region).getByText("40 лотов")).toBeInTheDocument();
    expect(within(region).getByText("180 лотов")).toBeInTheDocument();
    expect(within(region).getByText(/это снимок, а не обещание исполнения/)).toBeInTheDocument();
    expect(within(region).queryByText(/Видны не все уровни/)).not.toBeInTheDocument();

    await user.click(
      within(region).getByRole("button", { name: "Применить" }),
    );

    expect(onApplyAlternative).toHaveBeenCalledTimes(1);
    expect(onApplyAlternative).toHaveBeenCalledWith("87.6");
  });

  it("без альтернативы показывает сообщение, не рисует кнопку и не выводит нули", () => {
    renderCard({
      check: {
        ...checkFixture,
        alternative: null,
      },
    });

    const region = screen.getByRole("region", { name: "Альтернатива" });
    expect(
      within(region).getByText("Альтернатива не построена"),
    ).toBeInTheDocument();
    expect(
      within(region).queryByRole("button", { name: "Применить" }),
    ).not.toBeInTheDocument();
    expect(region).not.toHaveTextContent(/\d/);
  });

  it("показывает предупреждения списком", () => {
    renderCard();

    const region = screen.getByRole("region", { name: "Предупреждения" });
    const items = within(region).getAllByRole("listitem");
    expect(items).toHaveLength(checkFixture.warnings.length);
    checkFixture.warnings.forEach((warning, index) => {
      expect(items[index]).toHaveTextContent(warning);
    });
  });

  it("показывает бейдж оценки в шапке", () => {
    const { container } = renderCard();

    const header = container.querySelector(".hint-card__header");
    expect(header).not.toBeNull();
    expect(
      within(header as HTMLElement).getByText("оценка"),
    ).toBeInTheDocument();
  });

  it("без флагов показывает сообщение вместо пустого блока", () => {
    renderCard({
      check: {
        ...checkFixture,
        flags: [],
      },
    });

    const region = screen.getByRole("region", { name: "Проверки" });
    expect(
      within(region).getByText("Проверки не вернулись"),
    ).toBeInTheDocument();
    expect(within(region).queryAllByRole("article")).toHaveLength(0);
  });

  it("блокирует кнопку «Применить», пока идёт применение", () => {
    renderCard({ applying: true });

    expect(screen.getByRole("button", { name: "Применить" })).toBeDisabled();
  });

  it("держит порядок блоков карточки", () => {
    renderCard();

    expect(
      screen
        .getAllByRole("heading", { level: 3 })
        .map((heading) => heading.textContent),
    ).toEqual([
      "Исполнение",
      "Разложение IS",
      "Проверки",
      "Альтернатива",
      "Предупреждения",
    ]);
  });
});


  it("не выдаёт нулевое исполнение за VWAP и худшую цену", () => {
    renderCard({
      check: {
        ...checkFixture,
        execution: {
          ...checkFixture.execution,
          asIs: {
            ...checkFixture.execution.asIs,
            vwap: "88",
            worstPrice: "88",
            filledLots: 0,
            coverage: 0,
            slippageBps: 0,
          },
        },
      },
    });

    const region = screen.getByRole("region", { name: "Исполнение" });
    expect(within(region).getByText(/Сейчас не исполнится/)).toBeInTheDocument();
    expect(within(region).queryByText("VWAP")).not.toBeInTheDocument();
    expect(within(region).queryByText("Худшая цена")).not.toBeInTheDocument();
    expect(within(region).getByText("0,0 %")).toBeInTheDocument();
  });

  it("показывает коэффициент достаточности вместо процентов", () => {
    renderCard();

    expect(screen.getByText("Достаточность, ×")).toBeInTheDocument();
    expect(screen.queryByText("Достаточность, %")).not.toBeInTheDocument();
  });

describe("HintCard: факты стакана", () => {
  it("предупреждает, что видны не все уровни, когда стакан усечён", () => {
    // Фикстура типизирована как CheckResponse, поэтому альтернативу проверяем явно:
    // спред по nullable-полю сделал бы все её поля необязательными.
    const alternative = checkFixture.alternative;
    if (!alternative) {
      throw new Error("фикстура должна содержать альтернативу");
    }
    const truncated: CheckResponse = {
      ...checkFixture,
      alternative: { ...alternative, depthTruncated: true },
    };

    renderCard({ check: truncated });

    const region = screen.getByRole("region", { name: "Альтернатива" });
    expect(
      within(region).getByText(/Видны не все уровни: объём на пути может быть больше/),
    ).toBeInTheDocument();
  });
});

describe("HintCard: текст карточки", () => {
  const narrative = {
    contractVersion: 1,
    requestId: "n-1",
    text: "Издержки исполнения как есть: 22.4 б.п.",
    degraded: false,
    sources: [],
  };

  it("показывает ожидание, пока текст готовится", () => {
    renderCard({ narrative: null, narrativeLoading: true });

    const region = screen.getByRole("region", { name: "Что это значит" });
    expect(within(region).getByText(/Текст готовится/)).toBeInTheDocument();
  });

  it("показывает текст модели без пометки о деградации", () => {
    renderCard({ narrative, narrativeLoading: false });

    const region = screen.getByRole("region", { name: "Что это значит" });
    expect(within(region).getByText(narrative.text)).toBeInTheDocument();
    expect(within(region).queryByText(/собран без модели/)).not.toBeInTheDocument();
  });

  it("помечает текст, собранный без модели", () => {
    renderCard({ narrative: { ...narrative, degraded: true }, narrativeLoading: false });

    const region = screen.getByRole("region", { name: "Что это значит" });
    expect(within(region).getByText(/собран без модели/)).toBeInTheDocument();
  });

  it("не рисует блок текста, если текста нет", () => {
    renderCard({ narrative: null, narrativeLoading: false });

    expect(screen.queryByRole("region", { name: "Что это значит" })).not.toBeInTheDocument();
  });
});

describe("HintCard: расследование аномалий", () => {
  const anomaly = {
    kind: "near_event" as const,
    severity: "warning" as const,
    message: "Событие по бумаге через 2 дн.",
    actual: 2,
    threshold: 7,
    window: "7 календарных дней",
  };
  const answer = {
    contractVersion: 1,
    requestId: "i-1",
    anomalies: [anomaly],
    facts: [{ tool: "invest_get_share_dividends", at: "2026-11-17T12:50:00Z", arguments: {}, summary: "invest_get_share_dividends: записей 1" }],
    text: "Дивидендная отсечка через два дня.",
    degraded: false,
    sources: [],
  };

  it("не рисует раздел на спокойной заявке", () => {
    renderCard();

    expect(screen.queryByRole("region", { name: "Что могло повлиять" })).not.toBeInTheDocument();
  });

  it("показывает аномалию и ожидание расследования", () => {
    renderCard({ check: checkWithAnomaly, investigation: null, investigationLoading: true });

    const region = screen.getByRole("region", { name: "Что могло повлиять" });
    expect(within(region).getByText(/Событие по бумаге через 2 дн\./)).toBeInTheDocument();
    expect(within(region).getByText(/Расследование идёт/)).toBeInTheDocument();
  });

  it("показывает факты и объяснение", () => {
    renderCard({ check: checkWithAnomaly, investigation: answer, investigationLoading: false });

    const region = screen.getByRole("region", { name: "Что могло повлиять" });
    expect(within(region).getByText("Дивидендная отсечка через два дня.")).toBeInTheDocument();
    expect(within(region).getByText(/invest_get_share_dividends: записей 1/)).toBeInTheDocument();
  });

  it("показывает незавершённость вместо выдумки", () => {
    renderCard({
      check: checkWithAnomaly,
      investigation: { ...answer, text: "", degraded: true, reason: "no_evidence" },
      investigationLoading: false,
    });

    const region = screen.getByRole("region", { name: "Что могло повлиять" });
    expect(within(region).getByText(/Расследование не завершено/)).toBeInTheDocument();
  });
});

describe("HintCard: расследование с шаблоном", () => {
  it("показывает шаблон с перечнем проверенного и пометку", () => {
    renderCard({
      check: checkWithAnomaly,
      investigation: {
        contractVersion: 1,
        requestId: "i-2",
        anomalies: [],
        facts: [{ tool: "invest_get_news", at: "2026-11-17T12:50:00Z", arguments: {}, summary: "invest_get_news: записей 2" }],
        text: "Проверено: invest_get_news: записей 2. Причина не установлена.",
        degraded: true,
        reason: "numbers",
        sources: [],
      },
      investigationLoading: false,
    });

    const region = screen.getByRole("region", { name: "Что могло повлиять" });
    expect(within(region).getByText(/Причина не установлена/)).toBeInTheDocument();
    expect(within(region).getByText(/Расследование не завершено/)).toBeInTheDocument();
  });
});

describe("HintCard: дивиденды", () => {
  it("не рисует раздел, когда дивидендов нет", () => {
    renderCard();

    expect(screen.queryByRole("region", { name: "Дивиденды" })).not.toBeInTheDocument();
  });

  it("показывает даты, сумму и доходность ближайшего дивиденда", () => {
    renderCard({ check: checkWithDividend });

    const region = screen.getByRole("region", { name: "Дивиденды" });
    expect(within(region).getByText(/Последний день покупки с дивидендом: 08\.12\.2026/)).toBeInTheDocument();
    expect(within(region).getByText(/через 10 дней/)).toBeInTheDocument();
    expect(within(region).getByText(/Отсечка реестра: 09\.12\.2026/)).toBeInTheDocument();
    expect(within(region).getByText(/535\.00 ₽ на акцию, доходность 5\.12%/)).toBeInTheDocument();
  });

  it("честно говорит, когда дивиденды не проверены", () => {
    renderCard({
      check: { ...checkFixture, dividends: { checked: false, nearest: null } },
    });

    const region = screen.getByRole("region", { name: "Дивиденды" });
    expect(within(region).getByText(/Дивиденды не проверены/)).toBeInTheDocument();
  });
});

describe("HintCard: внешний клиент и текст флага", () => {
  it("рисует флаг без текста, когда внешний клиент строит свою формулировку", () => {
    renderCard({
      check: {
        ...checkFixture,
        flags: checkFixture.flags.map((flag) => ({ ...flag, message: null })),
      },
    });

    expect(screen.getByRole("region", { name: "Проверки" })).toBeInTheDocument();
    expect(screen.queryByText(/Проскальзывание 31\.39 б\.п\./)).not.toBeInTheDocument();
  });
});

describe("HintCard: отказ проверки", () => {
  const blocked = (message: string, onRetry = vi.fn()) => ({
    title: "Проверка не выполнена",
    message,
    actionLabel: "Повторить проверку",
    onRetry,
  });

  it("профиль и квалификация объясняются разными текстами и без чисел", () => {
    const { rerender } = render(<HintCard check={null} blocked={blocked(BLOCKED_TEXT.profile)} />);

    expect(screen.getByRole("heading", { name: "Проверка не выполнена" })).toBeInTheDocument();
    expect(screen.getByText(/Профиль счёта не ответил/)).toBeInTheDocument();
    expect(screen.queryByText(/%/)).toBeNull();
    expect(screen.queryByText(/₽/)).toBeNull();

    rerender(<HintCard check={null} blocked={blocked(BLOCKED_TEXT.qualification)} />);

    expect(screen.getByText(/требует подтверждённой квалификации/)).toBeInTheDocument();
    expect(screen.queryByText(/Профиль счёта не ответил/)).toBeNull();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("у отказа одно действие, и оно повторяет проверку", async () => {
    const onRetry = vi.fn();
    render(<HintCard check={null} blocked={blocked(BLOCKED_TEXT.profile, onRetry)} />);

    const buttons = screen.getAllByRole("button");
    expect(buttons).toHaveLength(1);

    await userEvent.click(buttons[0]);
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("без ответа и без отказа карточка не рисует ничего", () => {
    const { container } = render(<HintCard check={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
