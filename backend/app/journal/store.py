# START_MODULE_CONTRACT
#   PURPOSE: Вести append-only журнал действий клиента: конверт события, цепочка хешей,
#     идемпотентность в пространстве сессии, ограничение размера и защита от подделки данных.
#   SCOPE: Запись, чтение и проверка событий JSONL. Разбор сессий и CSV — в report.py; маршруты — в api/routes.
#   DEPENDS: none
#   LINKS: M-ACTION-JOURNAL, V-M-ACTION-JOURNAL
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   EVENT_VERSION - версия схемы события
#   MAX_KEY_LENGTH - предел длины имени параметра
#   MAX_VALUE_LENGTH - предел длины значения параметра
#   MAX_EVENT_BYTES - предел размера одного события
#   HASH_LENGTH - длина хеша в цепочке
#   SESSION_PATTERN - допустимые символы идентификатора сессии
#   log - логгер журнала
#   STEP_NAMES - допустимые шаги сессии
#   MAX_KEYS - предел числа параметров в одном событии
#   MAX_EVENT_BYTES - предел размера одного события
#   ANCHOR_SUFFIX - суффикс файла-якоря с числом событий и хешем головы
#   JournalStore - append-only хранилище событий с цепочкой хешей и якорем
#   JournalStore.append - записать событие, вернув событие или None
#   JournalStore.append_with_reason - записать событие и назвать причину отказа
#   AppendOutcome - событие и причина отказа при записи
#   JournalStore.read - прочитать события по порядку
#   JournalStore.verify - проверить цепочку хешей
#   JournalStore.verify_anchored - проверить цепочку и якорь (видит удаление хвоста)
#   TAIL_WINDOW_LINES - сколько последних строк читается для сверки номеров
#   TAIL_WINDOW_BYTES - сколько байт хвоста читается с конца файла
#   instance_id - идентификатор процесса, который пишет события
#   clean_value - очистить значение клиента перед записью
#   safe_session - привести идентификатор сессии к безопасному виду
#   utc_now - текущее время в UTC в формате ISO-8601
#   sessions_of - сгруппировать события по сессиям
# END_MODULE_MAP
"""Журнал действий: JSONL, append-only, с цепочкой хешей и якорем.

Коротко о решениях (подробнее — ADR-0021 и ADR-0006): файл дописывается и не перезаписывается,
события связаны хешем предыдущего, значения клиента очищаются, размер файла ограничен, а рядом
лежит якорь с числом событий и хешем головы — иначе удаление последней строки было бы незаметным.
Любая ошибка записи глушится: журнал не вправе ломать проверку заявки.

Писатель должен быть один на файл: два процесса разойдутся в цепочке и номерах шагов. Это
зафиксировано в ADR-0021 и в `ops.md`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
from contextlib import contextmanager
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger("journal")

# Версия схемы события: ломающее изменение полей поднимает её, добавление необязательных — нет.
EVENT_VERSION = 1

# Допустимые шаги сессии: пять шагов сценария плюс служебная запись неизвестного шага.
STEP_NAMES = frozenset({"check", "alternative_applied", "order_sent", "status_seen", "unknown"})

# Пределы: длинные строки, переводы строк и тысячи ключей — способы испортить или раздуть журнал.
MAX_KEY_LENGTH = 60
MAX_VALUE_LENGTH = 300
MAX_KEYS = 20
MAX_EVENT_BYTES = 4096
# Хвост, по которому восстанавливаются номера шагов при нескольких писателях: последние строки
# читаются с конца файла, а не перечитыванием всего журнала.
TAIL_WINDOW_LINES = 200
TAIL_WINDOW_BYTES = 64 * 1024
HASH_LENGTH = 32
ANCHOR_SUFFIX = ".head"

# Идентификатор сессии приходит заголовком: пускаем только безопасные символы.
SESSION_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,64}")


# START_CONTRACT: utc_now
#   PURPOSE: Время события в UTC в формате ISO-8601 с суффиксом Z.
#   INPUTS: {}
#   OUTPUTS: { str - отметка времени }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: utc_now
def utc_now() -> str:
    """Отметка времени в UTC: одинаковый вид в любом часовом поясе."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# START_CONTRACT: instance_id
#   PURPOSE: Идентификатор писателя: по нему видно, какой процесс записал событие.
#   INPUTS: {}
#   OUTPUTS: { str - хост и номер процесса }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: instance_id
def instance_id() -> str:
    """Хост и номер процесса: не персональные данные, но помогают разобрать журнал."""
    try:
        host = socket.gethostname()
    except OSError:
        host = "unknown"
    return f"{host}:{os.getpid()}"[:60]


# START_CONTRACT: clean_value
#   PURPOSE: Очистить значение клиента: убрать переводы строк и обрезать длину.
#   INPUTS: { value: Any - значение из запроса }
#   OUTPUTS: { str - безопасное значение }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: clean_value
def clean_value(value: Any) -> str:
    """Значение без переводов строк и в пределах длины."""
    if value is None:
        return ""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return text[:MAX_VALUE_LENGTH]


def safe_session(value: Any) -> str:
    """Идентификатор сессии из заголовка: только безопасные символы, иначе пусто."""
    text = "" if value is None else str(value).strip()
    return text if SESSION_PATTERN.fullmatch(text) else ""


def _clean_params(params: Mapping[str, Any] | None) -> dict[str, str]:
    """Плоские параметры: ограниченное число ключей, значения без переводов строк."""
    cleaned: dict[str, str] = {}
    for key, value in list((params or {}).items())[:MAX_KEYS]:
        name = clean_value(key)[:MAX_KEY_LENGTH]
        if name:
            cleaned[name] = clean_value(value)
    return cleaned


def _canonical(payload: Mapping[str, Any]) -> str:
    """Канонический JSON: одинаковый порядок ключей даёт одинаковый хеш."""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _chain_digest(prev_hash: str, payload: Mapping[str, Any]) -> str:
    """Хеш элемента цепочки: связывает событие с предыдущим, поэтому правка ломает цепочку."""
    material = prev_hash + _canonical(payload)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:HASH_LENGTH]


def _anchor_path(path: Path) -> Path:
    return path.with_name(path.name + ANCHOR_SUFFIX)


# START_CONTRACT: AppendOutcome
#   PURPOSE: Исход записи в журнал: событие либо причина отказа для клиента.
#   INPUTS: { event: dict | None - записанное событие, reason: str | None - disabled, duplicate,
#             too_large, failed }
#   OUTPUTS: { AppendOutcome }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: AppendOutcome
@dataclass(frozen=True)
class AppendOutcome:
    """Исход записи: событие и причина, если записать не удалось."""

    event: dict[str, Any] | None
    reason: str | None = None


@dataclass
class JournalStore:
    """Append-only хранилище: дописывает строки, помнит цепочку и держит якорь."""

    path: Path
    max_bytes: int = 5_000_000
    keep_files: int = 5
    enabled: bool = True
    _event_ids: set[str] = field(default_factory=set, repr=False)
    _seq: dict[str, int] = field(default_factory=dict, repr=False)
    _prev_hash: str = field(default="", repr=False)
    _loaded: bool = field(default=False, repr=False)
    _count: int = field(default=0, repr=False)

    # START_CONTRACT: JournalStore.append
    #   PURPOSE: Дописать событие: заполнить конверт, связать хешем, записать строку и якорь.
    #   INPUTS: { step: str - шаг сессии, action: str - действие, before/after: Mapping | None,
    #             session_id: str | None, correlation_id: str | None, event_id: str | None }
    #   OUTPUTS: { dict | None - записанное событие или None, если писать не стали }
    #   SIDE_EFFECTS: [пишет строку журнала и файл-якорь]
    # END_CONTRACT: JournalStore.append
    def append(
        self,
        *,
        step: str,
        action: str,
        before: Mapping[str, Any] | None = None,
        after: Mapping[str, Any] | None = None,
        session_id: str | None = None,
        correlation_id: str | None = None,
        event_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Записать событие; повтор в той же сессии с тем же eventId не создаёт вторую строку."""
        return self.append_with_reason(
            step=step, action=action, before=before, after=after,
            session_id=session_id, correlation_id=correlation_id, event_id=event_id,
        ).event

    # START_CONTRACT: JournalStore.append_with_reason
    #   PURPOSE: Записать событие и назвать причину, если запись не состоялась: клиент должен
    #     различать «уже записано» и «не записалось, повтори».
    #   INPUTS: { те же, что у append }
    #   OUTPUTS: { AppendOutcome - событие и причина: disabled, duplicate, too_large, failed }
    #   SIDE_EFFECTS: [пишет строку журнала и файл-якорь]
    # END_CONTRACT: JournalStore.append_with_reason
    def append_with_reason(
        self,
        *,
        step: str,
        action: str,
        before: Mapping[str, Any] | None = None,
        after: Mapping[str, Any] | None = None,
        session_id: str | None = None,
        correlation_id: str | None = None,
        event_id: str | None = None,
    ) -> AppendOutcome:
        """Записать событие и вернуть исход: событие либо причину отказа."""
        if not self.enabled:
            return AppendOutcome(None, "disabled")
        try:
            self._load()
            with self._locked():
                event = self._append_locked(
                    step=step, action=action, before=before, after=after,
                    session_id=session_id, correlation_id=correlation_id, event_id=event_id,
                )
                if event is None:
                    # Отличаем дубль от слишком большого события по состоянию до записи.
                    session = safe_session(session_id) or safe_session(correlation_id) or "unknown"
                    identity = clean_value(event_id)
                    if identity and f"{session}:{identity}" in self._event_ids:
                        return AppendOutcome(None, "duplicate")
                    return AppendOutcome(None, "too_large")
                return AppendOutcome(event, None)
        except (OSError, ValueError, TypeError) as error:
            log.warning("journal_write_failed", path=str(self.path), error=str(error))
            return AppendOutcome(None, "failed")

    def _append_locked(
        self,
        *,
        step: str,
        action: str,
        before: Mapping[str, Any] | None,
        after: Mapping[str, Any] | None,
        session_id: str | None,
        correlation_id: str | None,
        event_id: str | None,
    ) -> dict[str, Any] | None:
        """Собрать и записать событие под блокировкой: состояние сверено с файлом и якорем."""
        try:
            self._sync_from_storage()
            session = safe_session(session_id) or safe_session(correlation_id) or "unknown"
            identity = clean_value(event_id)
            # Пространство имён — сессия: чужой eventId не может погасить чужое событие.
            key = f"{session}:{identity}" if identity else ""
            if key and key in self._event_ids:
                return None
            seq = self._seq.get(session, 0) + 1
            event = {
                "eventVersion": EVENT_VERSION,
                "eventId": identity or hashlib.sha256(
                    f"{session}:{seq}:{action}:{utc_now()}".encode("utf-8")
                ).hexdigest()[:HASH_LENGTH],
                "sessionId": session,
                "seq": seq,
                "correlationId": clean_value(correlation_id),
                "step": step if step in STEP_NAMES else "unknown",
                "action": clean_value(action),
                "at": utc_now(),
                "instance": instance_id(),
                "before": _clean_params(before),
                "after": _clean_params(after),
                "prevHash": self._prev_hash,
            }
            event["hash"] = _chain_digest(self._prev_hash, event)
            if len(_canonical(event).encode("utf-8")) > MAX_EVENT_BYTES:
                log.warning("journal_event_too_large", path=str(self.path))
                return None
            self._rotate_if_needed()
            self._write_line(event)
            self._count += 1
            self._write_anchor(event)
            if key:
                self._event_ids.add(key)
            self._seq[session] = seq
            self._prev_hash = event["hash"]
            return event
        except (OSError, ValueError, TypeError):
            # Ошибку не глушим: вызывающий решает, отличить ли сбой записи от слишком большого
            # события. Журнал по-прежнему не ломает проверку заявки — см. append_with_reason.
            raise

    def read(self) -> tuple[dict[str, Any], ...]:
        """Прочитать события текущего файла по порядку записи; битые строки пропускаются."""
        events: list[dict[str, Any]] = []
        for line in self._iter_lines(self.path):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return tuple(events)

    # START_CONTRACT: JournalStore.verify
    #   PURPOSE: Проверить цепочку хешей: правка строки ломает её, а стык сегментов учитывается.
    #   INPUTS: {}
    #   OUTPUTS: { tuple[bool, int | None] - цела ли цепочка и номер первой сломанной строки }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: JournalStore.verify
    def verify(self) -> tuple[bool, int | None]:
        """Целостность цепочки: стык с предыдущим сегментом, затем каждая строка."""
        expected = self._previous_segment_hash()
        for index, line in enumerate(self._iter_lines(self.path)):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return False, index
            if event.get("prevHash") != expected:
                return False, index
            payload = {key: value for key, value in event.items() if key != "hash"}
            if _chain_digest(expected, payload) != event.get("hash"):
                return False, index
            expected = event["hash"]
        return True, None

    # START_CONTRACT: JournalStore.verify_anchored
    #   PURPOSE: Проверить цепочку вместе с якорем: удаление последних строк или опустошение файла
    #     цепочкой не видно, а якорь это ловит.
    #   INPUTS: {}
    #   OUTPUTS: { dict - цела ли цепочка, что именно не сошлось и есть ли якорь }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: JournalStore.verify_anchored
    def verify_anchored(self) -> dict[str, Any]:
        """Цепочка и якорь: `reason` говорит, что именно не сошлось."""
        ok, broken_at = self.verify()
        events = self.read()
        head = str(events[-1].get("hash") or "") if events else ""
        anchor = self._read_anchor()
        if anchor is None:
            # Якоря нет (старый файл или его удалили): честно говорим, что хвост не подтверждён.
            return {"ok": ok, "brokenAt": broken_at, "events": len(events), "anchored": False,
                    "reason": None if ok else "chain"}
        if anchor.get("events") != len(events) or anchor.get("head") != head:
            return {"ok": False, "brokenAt": broken_at, "events": len(events), "anchored": True,
                    "reason": "tail"}
        return {"ok": ok, "brokenAt": broken_at, "events": len(events), "anchored": True,
                "reason": None if ok else "chain"}

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Блокировка файла на одну запись: два процесса не разойдутся в цепочке."""
        try:
            import fcntl
        except ImportError:  # pragma: no cover - платформа без flock
            log.warning("journal_lock_unavailable", path=str(self.path))
            yield
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Блокировка на отдельном файле: захват не создаёт пустой журнал.
        lock_path = self.path.with_name(self.path.name + ".lock")
        descriptor = os.open(lock_path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _sync_from_storage(self) -> None:
        """Под блокировкой привести состояние к файлу: хеш головы, число событий, номера сессий."""
        anchor = self._read_anchor()
        foreign_write = False
        if anchor is not None:
            head = str(anchor.get("head") or "")
            if head:
                # Якорь разошёлся с нашим состоянием — значит писал другой процесс.
                foreign_write = bool(self._prev_hash) and head != self._prev_hash
                self._prev_hash = head
            count = anchor.get("events")
            if isinstance(count, int) and count >= 0:
                self._count = count
        if not foreign_write:
            # Обычный случай: писали только мы, хвост разбирать не нужно.
            return
        for event in self._tail_events():
            session = safe_session(event.get("sessionId")) or "unknown"
            self._seq[session] = max(self._seq.get(session, 0), self._int(event.get("seq")))
            identity = str(event.get("eventId") or "")
            if identity:
                self._event_ids.add(f"{session}:{identity}")

    def _tail_lines(self, byte_window: int = TAIL_WINDOW_BYTES) -> list[str]:
        """Последние строки файла: читаются с конца, чтобы запись не дорожала с размером журнала."""
        if not self.path.exists():
            return []
        size = self.path.stat().st_size
        with self.path.open("rb") as stream:
            if size > byte_window:
                stream.seek(size - byte_window)
                chunk = stream.read()
                # Первая строка окна может быть обрезана: её отбрасываем.
                parts = chunk.split(b"\n")[1:]
            else:
                parts = stream.read().split(b"\n")
        return [part.decode("utf-8") for part in parts if part.strip()]

    def _tail_events(self, limit: int = TAIL_WINDOW_LINES) -> list[dict[str, Any]]:
        """Последние события файла: нужны, чтобы увидеть записи других процессов."""
        tail: list[dict[str, Any]] = []
        for line in self._tail_lines()[-limit:]:
            try:
                tail.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return tail

    def _iter_lines(self, path: Path) -> Iterable[str]:
        if not path.exists():
            return ()
        return (line for line in path.read_text(encoding="utf-8").splitlines() if line.strip())

    def _previous_segment_hash(self) -> str:
        """Хеш головы предыдущего сегмента: после ротации цепочка продолжается, а не начинается."""
        previous = self.path.with_name(f"{self.path.name}.1")
        if not previous.exists():
            return ""
        lines = [line for line in previous.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not lines:
            return ""
        try:
            return str(json.loads(lines[-1]).get("hash") or "")
        except json.JSONDecodeError:
            return ""

    def _load(self) -> None:
        """Поднять состояние из файла: идентификаторы, номера шагов и последний хеш."""
        if self._loaded:
            return
        self._loaded = True
        loaded = self.read()
        self._count = len(loaded)
        for event in loaded:
            identity = str(event.get("eventId") or "")
            session = safe_session(event.get("sessionId")) or "unknown"
            if identity:
                self._event_ids.add(f"{session}:{identity}")
            self._seq[session] = max(self._seq.get(session, 0), self._int(event.get("seq")))
            self._prev_hash = str(event.get("hash") or "")
        if not self._prev_hash:
            self._prev_hash = self._previous_segment_hash()

    @staticmethod
    def _int(value: Any) -> int:
        """Номер шага терпимо: битое значение не должно ронять запись и чтение."""
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    def _write_line(self, event: Mapping[str, Any]) -> None:
        """Дописать строку с правами только владельцу: журнал не читают посторонние."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = _canonical(event) + "\n"
        descriptor = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.write(descriptor, line.encode("utf-8"))
        finally:
            os.close(descriptor)

    def _write_anchor(self, event: Mapping[str, Any]) -> None:
        """Обновить якорь: число событий и хеш головы — так видно удаление хвоста.

        Счётчик держим в памяти: перечитывать файл на каждую запись значило бы платить за журнал
        ростом времени с числом событий.
        """
        anchor = {"events": self._count, "head": str(event.get("hash") or "")}
        _anchor_path(self.path).write_text(json.dumps(anchor, ensure_ascii=False), encoding="utf-8")

    def _read_anchor(self) -> dict[str, Any] | None:
        path = _anchor_path(self.path)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _rotate_if_needed(self) -> None:
        """Ограничить размер: старые файлы сохраняются вместе с якорями, цепочка продолжается."""
        if not self.path.exists() or self.path.stat().st_size < self.max_bytes:
            return
        keep = max(1, self.keep_files)
        for index in range(keep - 1, 0, -1):
            older = self.path.with_name(f"{self.path.name}.{index}")
            newer = self.path.with_name(f"{self.path.name}.{index + 1}")
            if older.exists():
                if index + 1 > keep:
                    older.unlink()
                    _anchor_path(older).unlink(missing_ok=True)
                else:
                    older.replace(newer)
                    if _anchor_path(older).exists():
                        _anchor_path(older).replace(_anchor_path(newer))
        # Хеш головы переносится в следующий сегмент: цепочка остаётся непрерывной.
        carried = self._prev_hash
        self.path.replace(self.path.with_name(f"{self.path.name}.1"))
        if _anchor_path(self.path).exists():
            _anchor_path(self.path).replace(_anchor_path(self.path.with_name(f"{self.path.name}.1")))
        self._seq = {}
        self._event_ids = set()
        self._count = 0
        self._prev_hash = carried
        log.info("journal_rotated", path=str(self.path))


# START_CONTRACT: sessions_of
#   PURPOSE: Сгруппировать события по сессиям в порядке номеров шагов.
#   INPUTS: { events: Sequence[Mapping] - события журнала }
#   OUTPUTS: { dict[str, list[dict]] - сессии и их события }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: sessions_of
def sessions_of(events: Sequence[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """События по сессиям: ключ — идентификатор сессии."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        grouped.setdefault(str(event.get("sessionId") or "unknown"), []).append(dict(event))
    for items in grouped.values():
        items.sort(key=lambda item: JournalStore._int(item.get("seq")))
    return grouped
