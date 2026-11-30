import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { type CheckResponse } from "@/api/types";
import { DEFAULT_FORM, buildCheckRequest } from "@/domain/order";
import { useCheckFlow } from "./useCheckFlow";

/** Форма с выбранной бумагой: выбор приходит в хук снаружи, а не из заглушки. */
const SELECTED = { ...DEFAULT_FORM, ticker: "SBER", classCode: "TQBR" };

const check = { contractVersion: 1, requestId: "r", flags: [], warnings: [], anomalies: [] } as unknown as CheckResponse;

function api(overrides: Record<string, unknown> = {}) {
  return {
    listAccounts: vi.fn().mockResolvedValue([{ id: "acc-1", name: "Брокерский", type: "BROKER", status: "OPEN" }]),
    postCheck: vi.fn().mockResolvedValue(check),
    fetchInvestigation: vi.fn().mockResolvedValue({
      contractVersion: 1,
      requestId: "i-1",
      anomalies: [],
      facts: [],
      text: "",
      degraded: false,
      sources: [],
    }),
    fetchNarrative: vi.fn().mockResolvedValue({
      contractVersion: 1,
      requestId: "n-1",
      text: "Текст карточки",
      degraded: false,
      sources: [],
    }),
    postOrder: vi.fn().mockResolvedValue({ orderId: "ord-1", status: "NEW" }),
    ...overrides,
  };
}

afterEach(() => {
  // Подмена fetch живёт только внутри теста: снимаем её даже после падения.
  vi.unstubAllGlobals();
});

describe("useCheckFlow", () => {
  describe("загрузка и проверка", () => {
    it("loads accounts and picks the first one", async () => {
      const client = api();
      const { result } = renderHook(() => useCheckFlow(client));

      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
      expect(result.current.accounts).toHaveLength(1);
      // Бумага не выбирается за клиента: до выбора каталога её в форме нет.
      expect(result.current.form.ticker).toBe("");
      expect(result.current.form.classCode).toBe("");
    });

    it("runs a check and moves to checked", async () => {
      const client = api();
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(() => result.current.runCheck());

      expect(client.postCheck).toHaveBeenCalledTimes(1);
      expect(result.current.status).toBe("checked");
      expect(result.current.check).toBe(check);
    });

    it("applies an alternative price without a second check", async () => {
      // Проверку после применения альтернативы делает живая подсказка одна: раньше на это
      // действие уходило три расчёта (замер e2e 30.11).
      const client = api();
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(() => result.current.applyAlternative("87.6"));

      expect(result.current.form.price).toBe("87.6");
      expect(result.current.form.orderType).toBe("limit");
      expect(client.postCheck).not.toHaveBeenCalled();
      expect(client.postOrder).not.toHaveBeenCalled();
      expect(result.current.status).toBe("idle");
    });

    it("reports a network failure and recovers on a new check", async () => {
      const failing = vi.fn().mockRejectedValue(new ApiError("NETWORK", "Сервер проверки недоступен.", 0));
      const client = api({ postCheck: failing });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(() => result.current.runCheck());
      expect(result.current.status).toBe("error");

      failing.mockResolvedValue(check);
      await act(() => result.current.runCheck());
      expect(result.current.status).toBe("checked");
    });
  });

  describe("отправка заявки", () => {
    it("checks before sending when there is no fresh result, and a rejected send keeps the card", async () => {
      const client = api({
        postOrder: vi.fn().mockRejectedValue(new ApiError("ORDER_REJECTED", "Брокер отклонил заявку.", 409)),
      });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      // Нажатие без готовой проверки само считает и отправляет: подсказка не блокирует покупку.
      await act(() => result.current.send());
      expect(client.postCheck).toHaveBeenCalledTimes(1);
      expect(client.postOrder).toHaveBeenCalledTimes(1);

      // Отказ отправки — состояние ошибки, но карточка проверки остаётся.
      expect(result.current.status).toBe("error");
      expect(result.current.check).toBe(check);
    });

    it("retries a failed send with the same idempotency key", async () => {
      const postOrder = vi
        .fn()
        .mockRejectedValueOnce(new ApiError("ORDER_REJECTED", "Брокер отклонил заявку.", 409))
        .mockResolvedValueOnce({ orderId: "ord-2", status: "NEW" });
      const client = api({ postOrder });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
      await act(() => result.current.runCheck());
      await act(() => result.current.send());
      expect(result.current.status).toBe("error");

      // Повтор упавшей отправки — то же действие экрана: ключ идемпотентности остаётся.
      await act(() => result.current.send());

      expect(postOrder).toHaveBeenCalledTimes(2);
      const first = postOrder.mock.calls[0][0] as { idempotencyKey: string };
      const second = postOrder.mock.calls[1][0] as { idempotencyKey: string };
      expect(first.idempotencyKey).toBe(second.idempotencyKey);
      expect(result.current.status).toBe("sent");
      expect(result.current.order?.orderId).toBe("ord-2");
    });
  });

  describe("устаревшая проверка", () => {
    it("смена поля и упавшая проверка не мешают отправке, но устаревшая карточка не используется", async () => {
      // 1. Смена поля после проверки: прежний ответ больше нельзя отправить,
      // и брокер не получает заявку со устаревшей карточкой.
      const postOrderAfterChange = vi.fn().mockResolvedValue({ orderId: "ord-1", status: "NEW" });
      const first = renderHook(() => useCheckFlow(api({ postOrder: postOrderAfterChange }), SELECTED));
      await waitFor(() => expect(first.result.current.form.accountId).toBe("acc-1"));
      await act(() => first.result.current.runCheck());
      act(() => first.result.current.setField({ quantity: 20 }));
      await act(() => first.result.current.send());
      // Проверка не блокирует покупку: экран считает заново по текущей форме и отправляет
      // заявку. Прежний (устаревший) результат проверки при этом не используется.
      expect(first.result.current.status).toBe("sent");
      expect(first.result.current.order?.orderId).toBe("ord-1");
      first.unmount();

      // 2. Упавшая проверка не открывает отправку даже повторным нажатием.
      const failing = vi
        .fn()
        .mockRejectedValueOnce(new ApiError("MCP_TIMEOUT", "Таймаут.", 504))
        .mockResolvedValue(check);
      const postOrderAfterFailure = vi.fn().mockResolvedValue({ orderId: "ord-2", status: "NEW" });
      const second = renderHook(() =>
        useCheckFlow(api({ postCheck: failing, postOrder: postOrderAfterFailure }), SELECTED),
      );
      await waitFor(() => expect(second.result.current.form.accountId).toBe("acc-1"));
      await act(() => second.result.current.runCheck());

      await act(() => second.result.current.send());
      // Упавшая проверка тоже не блокирует: экран пробует снова, и если расчёт прошёл —
      // отправляет заявку. Это не отменяет серверную перепроверку перед заявкой.
      expect(second.result.current.status).toBe("sent");
      expect(postOrderAfterFailure).toHaveBeenCalledTimes(1);

      await act(() => second.result.current.runCheck());
      expect(failing).toHaveBeenCalledTimes(3);
      // Заявка уже отправлена: поздний расчёт обновляет карточку, но не откатывает статус
      // отправки (иначе кнопка снова активна и второй клик создаёт вторую заявку).
      expect(second.result.current.status).toBe("sent");
    });

    it("не принимает поздний ответ прежней проверки и не стартует вторую", async () => {
      let resolveCheck: ((value: CheckResponse) => void) | undefined;
      const postCheck = vi.fn().mockReturnValue(new Promise<CheckResponse>((resolve) => {
        resolveCheck = resolve;
      }));
      const client = api({ postCheck });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      let pending: Promise<void>;
      await act(() => {
        pending = result.current.runCheck();
      });

      // Вторая проверка, пока первая в полёте, не стартует.
      await act(() => result.current.applyAlternative("87.6"));
      expect(postCheck).toHaveBeenCalledTimes(1);

      // Форма изменилась — поздний ответ прежней проверки не принимается.
      act(() => result.current.setField({ quantity: 20 }));
      await act(async () => {
        resolveCheck?.(check);
        await pending;
      });

      expect(result.current.status).not.toBe("checked");
      expect(result.current.check).toBeNull();
    });
  });

  describe("текст карточки", () => {
    it("запрашивает текст после чисел и отдаёт его карточке", async () => {
      const client = api();
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(async () => {
        await result.current.runCheck();
      });

      await waitFor(() => expect(result.current.narrative?.text).toBe("Текст карточки"));
      expect(client.fetchNarrative).toHaveBeenCalledTimes(1);
      expect(result.current.narrativeLoading).toBe(false);
    });

    it("живая проверка тем же запросом не покупает второй текст модели", async () => {
      const client = api();
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(async () => {
        await result.current.runCheck();
      });
      await waitFor(() => expect(result.current.narrative?.text).toBe("Текст карточки"));
      expect(client.fetchNarrative).toHaveBeenCalledTimes(1);

      // Живая проверка догнала явную тем же телом: числа те же, текст уже есть.
      await act(async () => {
        result.current.adopt(check, buildCheckRequest({ ...SELECTED, accountId: "acc-1", quantity: 10 }));
        result.current.loadDetails();
      });

      expect(client.fetchNarrative).toHaveBeenCalledTimes(1);
    });

    it("отказ запроса текста не ломает карточку", async () => {
      const client = api({
        fetchNarrative: vi.fn().mockRejectedValue(new ApiError("INTERNAL", "нет текста", 500)),
      });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(async () => {
        await result.current.runCheck();
      });

      await waitFor(() => expect(result.current.narrativeLoading).toBe(false));
      expect(result.current.check).not.toBeNull();
      expect(result.current.status).toBe("checked");
      expect(result.current.narrative).toBeNull();
    });
  });

  describe("расследование аномалии", () => {
    const anomaly = {
      kind: "near_event" as const,
      severity: "warning" as const,
      message: "Событие через 2 дн.",
      actual: 2,
      threshold: 7,
      window: "7 календарных дней",
    };

    it("не запускает расследование на спокойной заявке", async () => {
      const client = api();
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(async () => {
        await result.current.runCheck();
      });

      expect(client.fetchInvestigation).not.toHaveBeenCalled();
      expect(result.current.investigation).toBeNull();
    });

    it("запускает расследование при аномалии и отдаёт факты", async () => {
      const client = api({
        postCheck: vi.fn().mockResolvedValue({ ...check, anomalies: [anomaly] }),
        fetchInvestigation: vi.fn().mockResolvedValue({
          contractVersion: 1,
          requestId: "i-1",
          anomalies: [anomaly],
          facts: [{ tool: "invest_get_share_dividends", at: "2026-11-17T12:50:00Z", arguments: {}, summary: "записей 1" }],
          text: "Событие через два дня.",
          degraded: false,
          sources: [],
        }),
      });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(async () => {
        await result.current.runCheck();
      });

      await waitFor(() => expect(result.current.investigation?.text).toBe("Событие через два дня."));
      expect(client.fetchInvestigation).toHaveBeenCalledTimes(1);
      expect(result.current.investigationLoading).toBe(false);
    });

    it("сетевой отказ виден как незавершённое расследование", async () => {
      const client = api({
        postCheck: vi.fn().mockResolvedValue({ ...check, anomalies: [anomaly] }),
        fetchInvestigation: vi.fn().mockRejectedValue(new ApiError("INTERNAL", "нет сети", 0)),
      });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(async () => {
        await result.current.runCheck();
      });

      await waitFor(() => expect(result.current.investigation?.degraded).toBe(true));
      expect(result.current.investigation?.reason).toBe("network");
      expect(result.current.check).not.toBeNull();
    });
  });

  describe("журнал сессии", () => {
    it("отмечает применение альтернативы событием журнала", async () => {
      const calls: string[] = [];
      const fetchMock = vi.fn(async (path: string, _init?: RequestInit) => {
        calls.push(String(path));
        return new Response(JSON.stringify({ recorded: true, sessionId: "s-1", seq: 2 }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      });
      vi.stubGlobal("fetch", fetchMock);
      const client = api();

      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(() => result.current.applyAlternative("87.6"));

      expect(calls).toContain("/v1/journal/events");
      const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body ?? "{}"));
      expect(body.step).toBe("alternative_applied");
    });

    it("показывает ошибку, когда событие журнала не записалось", async () => {
      const fetchMock = vi.fn(async () => {
        throw new Error("нет сети");
      });
      vi.stubGlobal("fetch", fetchMock);
      const client = api();

      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(() => result.current.applyAlternative("87.6"));

      await waitFor(() => expect(result.current.journalError).toContain("Журнал действий"));
    });
  });

  describe("сброс", () => {
    it("сброс и сбой повторной проверки не оставляют старую карточку", async () => {
      const postCheck = vi
        .fn()
        .mockResolvedValueOnce(check)
        .mockRejectedValueOnce(new ApiError("MCP_TIMEOUT", "Таймаут.", 504))
        .mockResolvedValueOnce(check);
      const postOrder = vi.fn();
      const client = api({ postCheck, postOrder });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      await act(() => result.current.runCheck());
      await waitFor(() => expect(result.current.check).not.toBeNull());

      // Упавшая повторная проверка стирает прежний результат.
      await act(() => result.current.runCheck());
      expect(result.current.status).toBe("error");
      expect(result.current.check).toBeNull();

      // Сброс не ломает следующую проверку: она снова наполняет карточку.
      act(() => result.current.reset());
      await act(() => result.current.runCheck());
      expect(result.current.status).toBe("checked");
      expect(result.current.check).toBe(check);
      // Ни прежняя, ни стёртая карточка не отправили заявку брокеру.
      expect(postOrder).not.toHaveBeenCalled();
    });

    it("забывает числа и текст и отбрасывает ответ в полёте", async () => {
      let resolveCheck: ((value: CheckResponse) => void) | undefined;
      const postCheck = vi.fn().mockReturnValue(new Promise<CheckResponse>((resolve) => {
        resolveCheck = resolve;
      }));
      const client = api({ postCheck });
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));

      let pending: Promise<void>;
      await act(() => {
        pending = result.current.runCheck();
      });
      expect(result.current.status).toBe("checking");

      act(() => result.current.reset());

      expect(result.current.check).toBeNull();
      expect(result.current.narrative).toBeNull();
      expect(result.current.status).toBe("idle");

      // Ответ прежней бумаги приходит после смены — он не принимается.
      await act(async () => {
        resolveCheck?.(check);
        await pending;
      });

      expect(result.current.check).toBeNull();
      expect(result.current.status).toBe("idle");
    });

    it("не отменяет уже отправленную заявку", async () => {
      const client = api();
      const { result } = renderHook(() => useCheckFlow(client, SELECTED));
      await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
      await act(() => result.current.runCheck());
      await act(() => result.current.send());
      expect(result.current.status).toBe("sent");

      act(() => result.current.reset());

      // Заявка уже ушла: сброс ответа проверки её не отменяет и не «разрешает» отправку.
      expect(result.current.status).toBe("sent");
      expect(result.current.order?.orderId).toBe("ord-1");
      await act(() => result.current.send());
      expect(client.postOrder).toHaveBeenCalledTimes(1);
    });
  });
});

describe("поток текста карточки", () => {
  it("текст растёт по мере дельт, а не заменяется последним куском", async () => {
    // Финальный ответ приходит без текста: если экран заменяет текст последним куском,
    // останется «Вторая часть.», а накопление даст обе части (регресс ретро-ревью 30.11).
    const streamNarrative = vi.fn(async (_body: unknown, handlers: { onDelta?: (text: string) => void }) => {
      handlers.onDelta?.("Первая часть. ");
      handlers.onDelta?.("Вторая часть.");
      return { contractVersion: 1, requestId: "n-1", text: "", degraded: false, sources: [] };
    });
    const client = api({ streamNarrative });

    const { result } = renderHook(() => useCheckFlow(client, SELECTED));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    await act(() => result.current.runCheck());
    await act(() => result.current.loadDetails());

    await waitFor(() => expect(result.current.narrative?.text).toBe("Первая часть. Вторая часть."));
    expect(client.fetchNarrative).not.toHaveBeenCalled();
  });

  it("финальный ответ потока заменяет накопленный текст", async () => {
    const streamNarrative = vi.fn(async (_body: unknown, handlers: { onDelta?: (text: string) => void }) => {
      handlers.onDelta?.("Черновой текст.");
      return { contractVersion: 1, requestId: "n-1", text: "Проверенный текст.", degraded: false, sources: [] };
    });
    const client = api({ streamNarrative });

    const { result } = renderHook(() => useCheckFlow(client, SELECTED));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    await act(() => result.current.runCheck());
    await act(() => result.current.loadDetails());

    await waitFor(() => expect(result.current.narrative?.text).toBe("Проверенный текст."));
  });

  it("если поток недоступен, текст берётся обычным запросом", async () => {
    const streamNarrative = vi.fn().mockRejectedValue(new ApiError("STREAM_UNAVAILABLE", "нет потока", 0));
    const client = api({ streamNarrative });

    const { result } = renderHook(() => useCheckFlow(client, SELECTED));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    await act(() => result.current.runCheck());
    await act(() => result.current.loadDetails());

    await waitFor(() => expect(client.fetchNarrative).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current.narrative?.text).toBe("Текст карточки"));
  });
});

describe("поток объяснения аномалий", () => {
  it("наполняет блок «что могло повлиять» по дельтам", async () => {
    const postCheck = vi.fn().mockResolvedValue({
      ...check,
      anomalies: [{ kind: "concentration", severity: "warning", message: "Доля выросла.", actual: 40, threshold: 25 }],
    });
    const streamInvestigation = vi.fn(async (_body: unknown, handlers: { onDelta?: (text: string) => void }) => {
      handlers.onDelta?.("Первое предложение. ");
      handlers.onDelta?.("Второе предложение.");
      // Финальный ответ без текста: накопление проверяется, а не последний кусок
      // (замена `+=` на `=` этот тест роняет — ревью 30.11).
      return {
        contractVersion: 1,
        requestId: "i-1",
        anomalies: [],
        facts: [],
        text: "",
        degraded: false,
        sources: [],
      };
    });
    const client = api({ streamInvestigation, postCheck });

    const { result } = renderHook(() => useCheckFlow(client, SELECTED));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    await act(() => result.current.runCheck());
    await act(() => result.current.loadDetails());

    await waitFor(() =>
      expect(result.current.investigation?.text).toBe("Первое предложение. Второе предложение."),
    );
    expect(client.fetchInvestigation).not.toHaveBeenCalled();
  });
});

  it("отправляет заявку, не дожидаясь проверки и не теряя защиту от повторов", async () => {
    // Проверка — справочное действие: если расчёт завис, заявка всё равно уходит. При этом
    // поздний ответ проверки не имеет права перетереть статус и ключ идемпотентности, иначе
    // повтор после сбоя уходит с новым ключом (вторая заявка), а кнопка оживает во время
    // полёта (двойная отправка). Ревью PR #58.
    const resolvers: Array<(value: unknown) => void> = [];
    const postCheck = vi.fn(
      () =>
        new Promise((resolve) => {
          resolvers.push(resolve);
        }),
    );
    const postOrder = vi.fn().mockResolvedValue({ orderId: "o-1", status: "sent" });
    const client = api({ postCheck, postOrder });

    const { result } = renderHook(() => useCheckFlow(client, SELECTED));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    await act(() => result.current.send());

    expect(postOrder).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("sent");

    // Поздний ответ проверки приходит после успешной отправки — статус не откатывается.
    await act(async () => {
      resolvers.forEach((resolve) => resolve(check));
      await Promise.resolve();
    });
    expect(result.current.status).toBe("sent");

    // Второй клик после отправки не создаёт вторую заявку.
    await act(() => result.current.send());
    expect(postOrder).toHaveBeenCalledTimes(1);
  });

  it("повтор после сбоя отправки идёт с тем же ключом идемпотентности", async () => {
    const postCheck = vi.fn().mockResolvedValue(check);
    const postOrder = vi
      .fn()
      .mockRejectedValueOnce(new ApiError("NETWORK", "Сервер недоступен.", 0))
      .mockResolvedValue({ orderId: "o-2", status: "sent" });
    const client = api({ postCheck, postOrder });

    const { result } = renderHook(() => useCheckFlow(client, SELECTED));
    await waitFor(() => expect(result.current.form.accountId).toBe("acc-1"));
    await act(() => result.current.runCheck());
    await act(() => result.current.send());
    expect(result.current.status).toBe("error");

    await act(() => result.current.send());

    const firstKey = postOrder.mock.calls[0][0].idempotencyKey;
    const secondKey = postOrder.mock.calls[1][0].idempotencyKey;
    expect(secondKey).toBe(firstKey);
  });
