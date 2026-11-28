"""C-008: журнал действий — конверт события, цепочка хешей, CSV и сводка."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import csv

from app.journal.report import JOURNAL_CSV_DELIMITER, params_to_text, summary, to_csv, verify_file, write_csv
from app.journal.store import JournalStore, sessions_of


def store(tmp_path: Path, **overrides: object) -> JournalStore:
    params: dict[str, object] = {"path": tmp_path / "journal.jsonl"}
    params.update(overrides)
    return JournalStore(**params)  # type: ignore[arg-type]


def test_append_writes_envelope_and_chain(tmp_path: Path) -> None:
    """Событие несёт конверт и связано с предыдущим хешем."""
    journal = store(tmp_path)

    first = journal.append(step="check", action="проверка заявки", session_id="s-1")
    second = journal.append(step="order_sent", action="отправка заявки", session_id="s-1")

    assert first is not None and second is not None
    assert first["eventVersion"] == 1
    assert first["seq"] == 1 and second["seq"] == 2
    assert first["prevHash"] == ""
    assert second["prevHash"] == first["hash"]
    assert first["at"].endswith("Z"), "время в UTC"
    assert len(journal.read()) == 2


def test_duplicate_event_is_not_written_twice(tmp_path: Path) -> None:
    """Повторная доставка с тем же идентификатором не создаёт дубль."""
    journal = store(tmp_path)

    first = journal.append(step="check", action="проверка", session_id="s-1", event_id="e-1")
    repeat = journal.append(step="check", action="проверка", session_id="s-1", event_id="e-1")

    assert first is not None and repeat is None
    assert len(journal.read()) == 1


def test_values_are_cleaned_from_newlines_and_length(tmp_path: Path) -> None:
    """Значения клиента не позволяют дописать чужое событие и не растут без предела."""
    journal = store(tmp_path)

    event = journal.append(
        step="check",
        action="проверка",
        session_id="s-1",
        before={"price": "300\n15", "note": "x" * 500},
    )
    assert event is not None

    written = journal.read()[0]
    assert "\n" not in written["before"]["price"] and "300 15" == written["before"]["price"]
    assert len(written["before"]["note"]) == 300


def test_unknown_step_is_marked_unknown(tmp_path: Path) -> None:
    """Неизвестный шаг не выдумывается: он помечается как unknown."""
    journal = store(tmp_path)

    event = journal.append(step="hack", action="что-то", session_id="s-1")

    assert event is not None and event["step"] == "unknown"


def test_chain_detects_tampering(tmp_path: Path) -> None:
    """Правка или удаление строки ломает цепочку хешей."""
    journal = store(tmp_path)
    journal.append(step="check", action="проверка", session_id="s-1")
    journal.append(step="order_sent", action="отправка", session_id="s-1")

    assert journal.verify() == (True, None)

    lines = (tmp_path / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["action"] = "подменённое действие"
    lines[0] = json.dumps(tampered, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    (tmp_path / "journal.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    ok, broken_at = journal.verify()
    assert ok is False and broken_at == 0


def test_file_is_written_for_owner_only(tmp_path: Path) -> None:
    """Права на файл не дают читать журнал посторонним."""
    journal = store(tmp_path)
    journal.append(step="check", action="проверка", session_id="s-1")

    mode = stat.S_IMODE(os.stat(tmp_path / "journal.jsonl").st_mode)
    assert mode == 0o600, oct(mode)


def test_rotation_keeps_old_files_and_starts_new(tmp_path: Path) -> None:
    """При достижении предела открывается новый файл, старый сохраняется."""
    journal = store(tmp_path, max_bytes=200, keep_files=2)

    for index in range(6):
        journal.append(step="check", action=f"проверка {index}", session_id="s-1")

    assert (tmp_path / "journal.jsonl").exists()
    assert (tmp_path / "journal.jsonl.1").exists(), "старый файл сохранён"


def test_write_failure_does_not_raise(tmp_path: Path) -> None:
    """Сбой записи журнала не поднимает исключение: проверку он ломать не вправе."""
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("файл вместо каталога", encoding="utf-8")
    journal = store(tmp_path, path=blocker / "journal.jsonl")

    assert journal.append(step="check", action="проверка", session_id="s-1") is None


def test_disabled_journal_writes_nothing(tmp_path: Path) -> None:
    """Выключенный журнал не пишет событий и не создаёт файл."""
    journal = store(tmp_path, enabled=False)

    assert journal.append(step="check", action="проверка", session_id="s-1") is None
    assert not (tmp_path / "journal.jsonl").exists()


# ── CSV и сводка ──


def five_step_session() -> list[dict[str, object]]:
    return [
        {"sessionId": "s-1", "seq": 1, "at": "2026-11-28T16:00:00Z", "step": "check",
         "action": "проверка заявки", "correlationId": "r-1", "before": {"price": "300.15", "quantity": "10"},
         "after": {}},
        {"sessionId": "s-1", "seq": 2, "at": "2026-11-28T16:00:10Z", "step": "alternative_applied",
         "action": "применена альтернатива", "correlationId": "r-2",
         "before": {"price": "300.15", "quantity": "10"}, "after": {"price": "300.10", "quantity": "10"}},
        {"sessionId": "s-1", "seq": 3, "at": "2026-11-28T16:00:20Z", "step": "check",
         "action": "повторная проверка", "correlationId": "r-3", "before": {"price": "300.10"}, "after": {}},
        {"sessionId": "s-1", "seq": 4, "at": "2026-11-28T16:00:30Z", "step": "order_sent",
         "action": "отправка заявки", "correlationId": "r-4", "before": {"price": "300.10"}, "after": {}},
        {"sessionId": "s-1", "seq": 5, "at": "2026-11-28T16:00:40Z", "step": "status_seen",
         "action": "статус заявки", "correlationId": "r-5", "before": {"status": "NEW"}, "after": {}},
    ]


def test_csv_is_a_table_with_header_and_bom() -> None:
    """CSV открывается таблицей: метка байтов, заголовок, одна строка на событие."""
    content = to_csv(five_step_session())

    lines = content.rstrip("\r\n").split("\r\n")
    assert lines[0] == "sessionId;seq;at;step;action;correlationId;before;after;instance"
    assert len(lines) == 6, "заголовок и пять событий"
    assert all(line.count(";") >= 7 for line in lines[1:]), "колонки не сдвигаются"


def test_csv_quotes_values_with_delimiter() -> None:
    """Значение с разделителем экранируется, строка не разъезжается."""
    content = to_csv([
        {"sessionId": "s-1", "seq": 1, "at": "2026-11-28T16:00:00Z", "step": "check",
         "action": "проверка", "correlationId": "", "before": {"note": "а;б"}, "after": {}},
    ])

    assert '"note=а;б"' in content


def test_write_csv_and_verify_file(tmp_path: Path) -> None:
    """Выгрузка пишется файлом, а целостность журнала проверяется отдельно."""
    journal = store(tmp_path)
    journal.append(step="check", action="проверка", session_id="s-1")

    path = write_csv(tmp_path / "journal.csv", journal.read())

    written = path.read_bytes()
    assert written.startswith(b"\xef\xbb\xbf"), "Excel ждёт метку порядка байтов"
    assert "sessionId;" in written.decode("utf-8-sig")
    report = verify_file(tmp_path / "journal.jsonl")
    assert report["ok"] is True and report["events"] == 1
    assert report["anchored"] is True, "якорь есть у нового журнала"


def test_summary_counts_sessions_and_changes() -> None:
    """Сводка считает сессии и изменившие решение, с оговоркой про малую выборку."""
    events = five_step_session()
    events.append({"sessionId": "s-2", "seq": 1, "at": "2026-11-28T16:01:00Z", "step": "check",
                   "action": "проверка", "correlationId": "r-6", "before": {"price": "1"}, "after": {}})

    result = summary(events)

    assert result["sessions"] == 2 and result["sessionsChanged"] == 1
    assert result["sessionsWithOrder"] == 1 and result["changeShare"] == 50
    assert result["steps"]["check"] == 3
    assert "малой выборке" in result["note"]


def test_sessions_are_ordered_by_sequence() -> None:
    """События сессии читаются по порядковому номеру, а не по порядку строк в файле."""
    grouped = sessions_of([
        {"sessionId": "s-1", "seq": 3, "step": "order_sent"},
        {"sessionId": "s-1", "seq": 1, "step": "check"},
        {"sessionId": "s-1", "seq": 2, "step": "alternative_applied"},
    ])

    assert [item["step"] for item in grouped["s-1"]] == ["check", "alternative_applied", "order_sent"]


def test_params_to_text_is_flat() -> None:
    """Параметры собираются в одну ячейку: вложенных структур в CSV нет."""
    assert params_to_text({"price": "300.10", "quantity": "10"}) == "price=300.10;quantity=10"
    assert params_to_text(None) == ""


# ── Маршруты: серверные события, клиентское событие, выгрузка ──


def journal_app(tmp_path: Path) -> Any:
    """Приложение с журналом во временном файле и подставным MCP-клиентом."""
    import uuid
    from datetime import date

    from app.config import Settings
    from app.main import create_app
    from app.service.check_service import CheckService
    from test_api import FakeClient, handlers

    app = create_app(
        Settings(
            token="test-token",
            journal_path=tmp_path / "journal.jsonl",
            journal_max_bytes=1_000_000,
            journal_keep_files=3,
            journal_export_enabled=True,
        )
    )
    app.state.check_service = CheckService(
        client=FakeClient(handlers()),
        today=date(2026, 11, 17),
        clock=lambda: 0.0,
        id_factory=lambda: uuid.UUID("7f1c2c9e-1a44-4b8e-9f3f-2d5a1c0b9e11"),
    )
    return app


async def post(app: Any, path: str, body: dict[str, Any], headers: dict[str, str] | None = None) -> Any:
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        return await http_client.post(path, json=body, headers=headers or {})


async def test_check_writes_session_event(tmp_path: Path) -> None:
    """Проверка заявки оставляет событие в сессии из заголовка."""
    from test_api import request_body

    app = journal_app(tmp_path)
    response = await post(app, "/v1/check", request_body(), {"X-Session-Id": "s-42"})

    assert response.status_code == 200
    events = JournalStore(path=tmp_path / "journal.jsonl").read()
    assert len(events) == 1
    event = events[0]
    assert event["sessionId"] == "s-42" and event["step"] == "check"
    assert event["before"]["ticker"] == "SBER" and event["before"]["quantity"] == "100"
    assert event["after"]["flags"], "в событии видно, какие проверки сработали"
    assert event["correlationId"] == response.json()["requestId"]


async def test_client_event_joins_the_same_session(tmp_path: Path) -> None:
    """Событие клиента попадает в ту же сессию и получает следующий номер."""
    from test_api import request_body

    app = journal_app(tmp_path)
    await post(app, "/v1/check", request_body(), {"X-Session-Id": "s-7"})

    recorded = await post(
        app,
        "/v1/journal/events",
        {
            "step": "alternative_applied",
            "action": "применена альтернатива",
            "before": {"price": "300.15", "quantity": "100"},
            "after": {"price": "300.10", "quantity": "100"},
            "eventId": "evt-1",
        },
        {"X-Session-Id": "s-7"},
    )

    assert recorded.status_code == 200
    assert recorded.json()["recorded"] is True and recorded.json()["seq"] == 2
    steps = [item["step"] for item in JournalStore(path=tmp_path / "journal.jsonl").read()]
    assert steps == ["check", "alternative_applied"]


async def test_client_event_without_session_does_not_mix(tmp_path: Path) -> None:
    """Без заголовка сессии событие не приклеивается к чужой сессии."""
    from test_api import request_body

    app = journal_app(tmp_path)
    await post(app, "/v1/check", request_body(), {"X-Session-Id": "s-1"})
    await post(app, "/v1/journal/events", {"step": "status_seen", "action": "статус заявки"})

    sessions = [item["sessionId"] for item in JournalStore(path=tmp_path / "journal.jsonl").read()]
    assert sessions == ["s-1", "unknown"]


async def test_repeated_client_event_is_not_recorded_twice(tmp_path: Path) -> None:
    """Повторная отправка того же события отвечает «не записано»."""
    app = journal_app(tmp_path)
    body = {"step": "status_seen", "action": "статус заявки", "eventId": "evt-9"}

    first = await post(app, "/v1/journal/events", body, {"X-Session-Id": "s-1"})
    second = await post(app, "/v1/journal/events", body, {"X-Session-Id": "s-1"})

    assert first.json()["recorded"] is True
    assert second.json()["recorded"] is False and second.json()["reason"] == "duplicate"
    assert len(JournalStore(path=tmp_path / "journal.jsonl").read()) == 1


async def test_export_and_summary_endpoints(tmp_path: Path) -> None:
    """Выгрузка отдаёт таблицу, сводка — сессии и целостность цепочки."""
    from httpx import ASGITransport, AsyncClient

    from test_api import request_body

    app = journal_app(tmp_path)
    await post(app, "/v1/check", request_body(), {"X-Session-Id": "s-5"})

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        exported = await http_client.get("/v1/journal/export.csv")
        report = await http_client.get("/v1/journal/summary")

    assert exported.status_code == 200
    assert exported.text.startswith("\ufeffsessionId;")
    assert "text/csv" in exported.headers["content-type"]
    payload = report.json()
    assert payload["sessions"] == 1 and payload["integrity"]["ok"] is True
    assert "малой выборке" in payload["note"]


async def test_journal_failure_does_not_break_check(tmp_path: Path) -> None:
    """Недоступный журнал не мешает проверке заявки."""
    from test_api import request_body

    blocker = tmp_path / "not-a-dir"
    blocker.write_text("файл вместо каталога", encoding="utf-8")
    app = journal_app(tmp_path)
    app.state.journal = JournalStore(path=blocker / "journal.jsonl")

    response = await post(app, "/v1/check", request_body(), {"X-Session-Id": "s-1"})

    assert response.status_code == 200
    assert not (blocker / "journal.jsonl").exists()


# ── Правки по ревью: инъекция, ротация, хвост, устойчивость ──


def test_csv_does_not_start_cells_with_formulas() -> None:
    """CSV-инъекция закрыта: ячейки клиента не начинаются с формульных символов."""
    events = [{
        "sessionId": "=1+1", "seq": 1, "at": "2026-11-28T16:00:00Z", "step": "check",
        "action": "=cmd|' /C calc'!A0", "correlationId": "@SUM(A1)",
        "before": {"note": "+SUM(A1:A9)", "ticker": "=1+1"}, "after": {},
    }]

    content = to_csv(events)
    row = content.split("\r\n")[1]
    cells = next(csv.reader([row], delimiter=JOURNAL_CSV_DELIMITER))

    for cell in cells:
        assert not cell.startswith(("=", "+", "-", "@")), f"ячейка начинается с формулы: {cell!r}"
    assert cells[0] == "'=1+1" and cells[4].startswith("'=cmd")


def test_rotation_keeps_chain_continuous(tmp_path: Path) -> None:
    """После ротации цепочка продолжается, а проверка не показывает ложную подделку."""
    journal = store(tmp_path, max_bytes=250, keep_files=3)
    for index in range(8):
        journal.append(step="check", action=f"проверка {index}", session_id="s-1")

    assert (tmp_path / "journal.jsonl.1").exists()
    assert journal.verify() == (True, None), "стык сегментов учитывается"
    assert journal.verify_anchored()["ok"] is True

    restarted = store(tmp_path, max_bytes=250, keep_files=3)
    assert restarted.verify() == (True, None), "после перезапуска цепочка тоже цела"


def test_tail_removal_is_detected(tmp_path: Path) -> None:
    """Удаление последних строк видно по якорю: цепочка сама этого не замечает."""
    journal = store(tmp_path)
    for index in range(3):
        journal.append(step="check", action=f"проверка {index}", session_id="s-1")
    assert journal.verify_anchored()["ok"] is True

    lines = (tmp_path / "journal.jsonl").read_text(encoding="utf-8").splitlines()
    (tmp_path / "journal.jsonl").write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")

    assert journal.verify() == (True, None), "цепочка оставшихся строк цела"
    report = journal.verify_anchored()
    assert report["ok"] is False and report["reason"] == "tail"


def test_empty_file_is_detected_as_tail_loss(tmp_path: Path) -> None:
    """Опустошение файла тоже ловится якорем."""
    journal = store(tmp_path)
    journal.append(step="check", action="проверка", session_id="s-1")
    (tmp_path / "journal.jsonl").write_text("", encoding="utf-8")

    assert journal.verify_anchored()["ok"] is False


def test_broken_line_does_not_break_writing(tmp_path: Path) -> None:
    """Битая строка в файле не роняет запись и чтение: журнал не вправе давать 500."""
    journal_path = tmp_path / "journal.jsonl"
    journal_path.write_text('{"eventId": "x", "seq": "не число"}\nбитая строка\n', encoding="utf-8")
    journal = store(tmp_path)

    event = journal.append(step="check", action="проверка", session_id="s-1")

    assert event is not None and event["seq"] == 1
    assert len(journal.read()) == 2, "битая строка пропускается, остальные читаются"


def test_event_id_is_namespaced_by_session(tmp_path: Path) -> None:
    """Одинаковый eventId в разных сессиях не гасит чужое событие."""
    journal = store(tmp_path)

    first = journal.append(step="check", action="проверка", session_id="s-1", event_id="evt-1")
    second = journal.append(step="check", action="проверка", session_id="s-2", event_id="evt-1")
    repeat = journal.append(step="check", action="проверка", session_id="s-1", event_id="evt-1")

    assert first is not None and second is not None
    assert repeat is None, "повтор внутри своей сессии не пишется"
    assert len(journal.read()) == 2


def test_huge_event_is_rejected(tmp_path: Path) -> None:
    """Слишком большое событие не проходит мимо предела размера."""
    journal = store(tmp_path, max_bytes=1000)
    before = {f"k{index}": "x" * 300 for index in range(20)}

    event = journal.append(step="check", action="проверка", session_id="s-1", before=before)

    assert event is None, "предел размера действует и на одно событие"
    assert not (tmp_path / "journal.jsonl").exists()


def test_session_with_formula_characters_is_not_used(tmp_path: Path) -> None:
    """Идентификатор сессии с опасными символами не попадает в журнал как есть."""
    from app.journal.store import safe_session

    assert safe_session("=1+1") == ""
    assert safe_session("s-1:ok.2") == "s-1:ok.2"
    journal = store(tmp_path)
    event = journal.append(step="check", action="проверка", session_id="=1+1")

    assert event is not None and event["sessionId"] == "unknown"


# ── Правки по ревью: доступ к журналу и валидация события ──


async def test_export_is_disabled_by_default(tmp_path: Path) -> None:
    """Выгрузка и сводка журнала по умолчанию выключены: история действий не раздаётся."""
    from httpx import ASGITransport, AsyncClient

    from app.config import Settings
    from app.main import create_app

    app = create_app(Settings(token="test-token", journal_path=tmp_path / "journal.jsonl"))
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        exported = await http_client.get("/v1/journal/export.csv")
        report = await http_client.get("/v1/journal/summary")

    assert exported.status_code == 404 and report.status_code == 404
    assert exported.json()["error"]["code"] == "JOURNAL_EXPORT_DISABLED"


async def test_unsafe_session_header_is_not_recorded(tmp_path: Path) -> None:
    """Опасный идентификатор сессии не попадает в журнал: берётся безопасная замена."""
    from test_api import request_body

    app = journal_app(tmp_path)
    response = await post(app, "/v1/check", request_body(), {"X-Session-Id": "=1+1"})

    events = JournalStore(path=tmp_path / "journal.jsonl").read()
    assert events[0]["sessionId"] != "=1+1"
    assert events[0]["sessionId"] == response.json()["requestId"], "без сессии опираемся на запрос"


async def test_formula_action_is_rejected(tmp_path: Path) -> None:
    """Действие с формульным началом не принимается: клиент не задаёт такое сам."""
    app = journal_app(tmp_path)

    response = await post(
        app,
        "/v1/journal/events",
        {"step": "alternative_applied", "action": "=cmd|' /C calc'!A0"},
        {"X-Session-Id": "s-1"},
    )

    assert response.status_code == 422


async def test_journal_has_no_token_and_no_account(tmp_path: Path) -> None:
    """Персональных данных в журнале нет: ни токена песочницы, ни идентификатора счёта."""
    from test_api import request_body

    app = journal_app(tmp_path)
    body = request_body()
    account = str(body["accountId"])
    await post(app, "/v1/check", body, {"X-Session-Id": "s-pii"})
    await post(app, "/v1/orders", {
        "accountId": account,
        "instrument": {"ticker": "SBER", "classCode": "TQBR"},
        "direction": "buy",
        "quantity": 1,
        "orderType": "limit",
        "price": "300.15",
        "idempotencyKey": "pii-key-1",
    }, {"X-Session-Id": "s-pii"})

    raw = (tmp_path / "journal.jsonl").read_text(encoding="utf-8")

    assert account not in raw, "идентификатор счёта в журнал не пишется"
    assert "test-token" not in raw, "токен песочницы в журнал не пишется"
    assert "s-pii" in raw, "сессия остаётся: по ней и разбирают действия"


async def test_broken_journal_summary_is_an_error(tmp_path: Path) -> None:
    """Ответ журнала проверяется схемой: расхождение становится ошибкой сервиса."""
    from app.api import routes

    app = journal_app(tmp_path)
    original = routes.journal_summary

    def broken(events):  # noqa: ANN001 - подмена для проверки схемы
        result = original(events)
        result["changeShare"] = 140
        return result

    routes.journal_summary = broken
    try:
        response = await post(app, "/v1/journal/events", {"step": "status_seen", "action": "статус"},
                              {"X-Session-Id": "s-1"})
        assert response.status_code == 200, "ответ события валиден"
        from httpx import ASGITransport, AsyncClient

        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as http_client:
            report = await http_client.get("/v1/journal/summary")
    finally:
        routes.journal_summary = original

    assert report.status_code == 500
    assert report.json()["error"]["code"] == "INTERNAL"


# ── C-019: два писателя, инстанс и обратная совместимость ──


def test_two_processes_keep_chain_valid(tmp_path: Path) -> None:
    """Два процесса дописывают один файл: цепочка цела, номера шагов одной сессии не дублируются."""
    import multiprocessing

    path = tmp_path / "journal.jsonl"

    def writer(worker: int, count: int) -> None:
        from app.journal.store import JournalStore

        journal = JournalStore(path=path)
        for index in range(count):
            journal.append(step="check", action=f"процесс {worker}, шаг {index}", session_id=f"s-{worker}")

    processes = [multiprocessing.Process(target=writer, args=(worker, 3)) for worker in (1, 2)]
    for process in processes:
        process.start()
    for process in processes:
        process.join()

    read_back = JournalStore(path=path)
    events = read_back.read()
    assert len(events) == 6, "оба процесса записали свои события"
    assert read_back.verify() == (True, None), "цепочка остаётся целой при двух писателях"
    for session in ("s-1", "s-2"):
        assert sorted(event["seq"] for event in events if event["sessionId"] == session) == [1, 2, 3]


def test_event_carries_instance(tmp_path: Path) -> None:
    """Событие несёт инстанс: по нему видно, какой процесс записал шаг."""
    from app.journal.store import instance_id

    event = store(tmp_path).append(step="check", action="проверка", session_id="s-1")

    assert event is not None
    assert event["instance"] == instance_id()
    assert ":" in event["instance"], "хост и номер процесса"


def test_old_events_without_instance_still_verify(tmp_path: Path) -> None:
    """Прежние файлы без поля инстанса читаются и проверяются как раньше."""
    from app.journal.store import _canonical, _chain_digest, JournalStore

    path = tmp_path / "journal.jsonl"
    journal = JournalStore(path=path)
    journal.append(step="check", action="проверка", session_id="s-1")
    journal.append(step="order_sent", action="отправка", session_id="s-1")

    previous = ""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        event.pop("instance", None)
        event.pop("hash", None)
        event["prevHash"] = previous
        event["hash"] = _chain_digest(previous, event)
        previous = event["hash"]
        lines.append(_canonical(event))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    legacy = JournalStore(path=path)
    assert legacy.verify() == (True, None)
    assert all("instance" not in event for event in legacy.read())


async def test_write_failure_is_not_reported_as_duplicate(tmp_path: Path, monkeypatch) -> None:
    """Сбой записи отличается от дубля и от слишком большого события."""
    from app.api.routes import journal_store

    app = journal_app(tmp_path)
    store = journal_store(app)

    def broken_write(event):  # noqa: ANN001 - подмена записи для проверки исхода
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store, "_write_line", broken_write)
    response = await post(app, "/v1/journal/events",
                          {"step": "status_seen", "action": "статус заявки"},
                          {"X-Session-Id": "s-1"})

    assert response.status_code == 200, "сбой журнала не ломает ответ"
    assert response.json()["recorded"] is False
    assert response.json()["reason"] == "failed", "сбой не должен выглядеть как дубль или переполнение"


async def test_too_large_event_is_named_separately(tmp_path: Path, monkeypatch) -> None:
    """Слишком большое событие — своя причина, а не «повтори»."""
    from app.journal import store as store_module

    monkeypatch.setattr(store_module, "MAX_EVENT_BYTES", 200)
    app = journal_app(tmp_path)
    response = await post(app, "/v1/journal/events",
                          {"step": "status_seen", "action": "статус заявки просмотрен"},
                          {"X-Session-Id": "s-1"})

    assert response.status_code == 200
    assert response.json()["reason"] == "too_large"
