# START_MODULE_CONTRACT
#   PURPOSE: Отчёты по журналу действий: таблица CSV для человека и сводка по сессиям.
#   SCOPE: Разбор событий, CSV и сводка. Запись событий — в store.py; маршруты — в api/routes.
#   DEPENDS: M-ACTION-JOURNAL
#   LINKS: M-ACTION-JOURNAL, V-M-ACTION-JOURNAL
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   CSV_COLUMNS - колонки выгрузки по порядку
#   JOURNAL_CSV_DELIMITER - разделитель CSV для русского Excel
#   FORMULA_PREFIXES - начала ячейки, которые Excel считает формулой
#   params_to_text - плоские параметры в одну ячейку
#   guard_cell - обезвредить ячейку, которая начинается с формулы
#   to_csv - выгрузить события таблицей
#   write_csv - записать выгрузку файлом
#   summary - сводка по сессиям: сколько их и сколько изменило решение
#   verify_file - проверить цепочку хешей в файле журнала
# END_MODULE_MAP
"""CSV и сводка по журналу.

CSV рассчитан на человека в русском Excel: UTF-8 с меткой порядка байтов, точка с запятой как
разделитель, кавычки по RFC 4180 — иначе Excel читает UTF-8 как системную кодировку и не делит
колонки. Машинный разбор при этом тоже работает: значения экранируются стандартно.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.journal.store import JournalStore, sessions_of

# Порядок колонок фиксирован: по нему читают глазами и по нему же строится заголовок.
CSV_COLUMNS = (
    "sessionId",
    "seq",
    "at",
    "step",
    "action",
    "correlationId",
    "before",
    "after",
    "instance",
)

# Русский Excel ожидает точку с запятой, потому что запятая у него — десятичный разделитель.
JOURNAL_CSV_DELIMITER = ";"


# Опасные начала ячейки: Excel воспринимает их как формулу и может выполнить команду.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


# START_CONTRACT: guard_cell
#   PURPOSE: Обезвредить ячейку CSV: значения из запроса не должны стать формулой в Excel.
#   INPUTS: { value: Any - значение ячейки }
#   OUTPUTS: { str - безопасная ячейка }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: guard_cell
def guard_cell(value: Any) -> str:
    """Ячейка с формульным началом получает апостроф: Excel покажет текст, а не посчитает."""
    text = "" if value is None else str(value)
    if text.startswith(FORMULA_PREFIXES):
        return "'" + text
    return text


# START_CONTRACT: params_to_text
#   PURPOSE: Собрать плоские параметры в одну ячейку CSV без вложенных структур.
#   INPUTS: { params: Mapping - параметры события }
#   OUTPUTS: { str - «ключ=значение» через точку с запятой }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: params_to_text
def params_to_text(params: Mapping[str, Any] | None) -> str:
    """Параметры одной строкой: ключ=значение, через точку с запятой."""
    if not params:
        return ""
    # Обезвреживаем каждую пару: ключ и значение приходят от клиента.
    return JOURNAL_CSV_DELIMITER.join(
        f"{guard_cell(key)}={guard_cell(value)}" for key, value in params.items()
    )


# START_CONTRACT: to_csv
#   PURPOSE: Выгрузить события таблицей: одна строка на событие, заголовок и метка байтов.
#   INPUTS: { events: Sequence[Mapping] - события журнала }
#   OUTPUTS: { str - содержимое CSV }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: to_csv
def to_csv(events: Sequence[Mapping[str, Any]]) -> str:
    """CSV с точкой с запятой и кавычками по RFC 4180; метку байтов добавляет вывод."""
    buffer = io.StringIO()
    writer = csv.writer(
        buffer, delimiter=JOURNAL_CSV_DELIMITER, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n"
    )
    writer.writerow(CSV_COLUMNS)
    for event in events:
        writer.writerow(
            [
                guard_cell(event.get("sessionId", "")),
                guard_cell(event.get("seq", "")),
                guard_cell(event.get("at", "")),
                guard_cell(event.get("step", "")),
                guard_cell(event.get("action", "")),
                guard_cell(event.get("correlationId", "")),
                guard_cell(params_to_text(event.get("before"))),
                guard_cell(params_to_text(event.get("after"))),
                guard_cell(event.get("instance", "")),
            ]
        )
    return buffer.getvalue()


def write_csv(path: Path, events: Sequence[Mapping[str, Any]]) -> Path:
    """Записать выгрузку файлом: UTF-8 с меткой порядка байтов для Excel."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_csv(events), encoding="utf-8-sig")
    return path


# START_CONTRACT: summary
#   PURPOSE: Показать направление по журналу: сколько сессий и сколько изменило решение.
#   INPUTS: { events: Sequence[Mapping] - события журнала }
#   OUTPUTS: { dict - сессии, изменившие решение, доля, счётчики шагов и оговорка }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: summary
def summary(events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Сводка по сессиям с честной оговоркой про малую выборку."""
    sessions = sessions_of(events)
    changed = 0
    with_order = 0
    for items in sessions.values():
        steps = [str(item.get("step")) for item in items]
        applied = any(
            item.get("step") == "alternative_applied" and item.get("before") != item.get("after")
            for item in items
        )
        checks = [item for item in items if item.get("step") == "check"]
        repeated = len(checks) > 1 and checks[0].get("before") != checks[-1].get("before")
        if applied or repeated:
            changed += 1
        if "order_sent" in steps:
            with_order += 1
    total = len(sessions)
    return {
        "sessions": total,
        "sessionsChanged": changed,
        "sessionsWithOrder": with_order,
        "changeShare": round(changed / total * 100) if total else 0,
        "events": len(events),
        "steps": {
            step: sum(1 for item in events if item.get("step") == step)
            for step in ("check", "alternative_applied", "order_sent", "status_seen")
        },
        "note": "Направление на малой выборке, а не доля на аудитории (ADR-0006).",
    }


# START_CONTRACT: verify_file
#   PURPOSE: Проверить целостность журнала в файле, не открывая хранилище на запись.
#   INPUTS: { path: Path - файл журнала }
#   OUTPUTS: { dict - цела ли цепочка, номер первой сломанной строки и число событий }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: verify_file
def verify_file(path: Path) -> dict[str, Any]:
    """Проверка цепочки и якоря: правка строки видна, удаление хвоста видно по якорю."""
    return JournalStore(path=path).verify_anchored()
