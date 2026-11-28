# START_MODULE_CONTRACT
#   PURPOSE: Вести append-only журнал действий клиента: конверт события, цепочка хешей,
#     идемпотентность, ограничение размера и защита от подделки через данные клиента.
#   SCOPE: Запись и чтение событий JSONL. Разбор сессий и CSV — в report.py; маршруты — в api/routes.
#   DEPENDS: none
#   LINKS: M-ACTION-JOURNAL, V-M-ACTION-JOURNAL
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   EVENT_VERSION - версия схемы события
#   MAX_KEY_LENGTH - предел длины имени параметра
#   MAX_VALUE_LENGTH - предел длины значения параметра
#   HASH_LENGTH - длина хеша события в цепочке
#   log - логгер журнала
#   STEP_NAMES - допустимые шаги сессии
#   JournalStore - append-only хранилище событий с цепочкой хешей
#   JournalStore.append - записать событие, вернув признак записи
#   JournalStore.read - прочитать события по порядку
#   JournalStore.verify - проверить цепочку хешей
#   _chain_digest - хеш элемента цепочки
#   clean_value - очистить значение клиента перед записью
#   sessions_of - сгруппировать события по сессиям
#   utc_now - текущее время в UTC в формате ISO-8601
# END_MODULE_MAP
"""Журнал действий: JSONL, append-only, с цепочкой хешей.

Почему так, а не иначе — в `docs/decisions/0021-journal-steps.md` и ADR-0006. Коротко: файл
дописывается и не перезаписывается, события связаны хешем предыдущего, значения клиента
очищаются, а размер файла ограничен — журнал не должен ни подделываться данными, ни съедать диск.
Любая ошибка записи глушится: журнал не вправе ломать проверку заявки.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger("journal")

# Версия схемы события: ломающее изменение полей поднимает её, добавление необязательных — нет.
EVENT_VERSION = 1

# Допустимые шаги сессии: пять шагов сценария плюс служебная запись отказа журнала.
STEP_NAMES = frozenset({"check", "alternative_applied", "order_sent", "status_seen", "unknown"})

# Пределы: длинные строки и переводы строк — способ дописать чужое событие, поэтому режем.
MAX_KEY_LENGTH = 60
MAX_VALUE_LENGTH = 300
HASH_LENGTH = 32


# START_CONTRACT: utc_now
#   PURPOSE: Время события в UTC в формате ISO-8601 с суффиксом Z.
#   INPUTS: {}
#   OUTPUTS: { str - отметка времени }
#   SIDE_EFFECTS: [none]
# END_CONTRACT: utc_now
def utc_now() -> str:
    """Отметка времени в UTC: одинаковый вид в любом часовом поясе."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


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
    text = text.replace("\r", " ").replace("\n", " ")
    return text[:MAX_VALUE_LENGTH]


def _clean_params(params: Mapping[str, Any] | None) -> dict[str, str]:
    """Плоские параметры: только ключи и значения, пригодные для CSV."""
    cleaned: dict[str, str] = {}
    for key, value in (params or {}).items():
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


@dataclass
class JournalStore:
    """Append-only хранилище: дописывает строки и помнит состояние цепочки."""

    path: Path
    max_bytes: int = 5_000_000
    keep_files: int = 5
    enabled: bool = True
    _event_ids: set[str] = field(default_factory=set, repr=False)
    _seq: dict[str, int] = field(default_factory=dict, repr=False)
    _prev_hash: str = field(default="", repr=False)
    _loaded: bool = field(default=False, repr=False)

    # START_CONTRACT: JournalStore.append
    #   PURPOSE: Дописать событие: заполнить конверт, связать хешем и записать строку.
    #   INPUTS: { step: str - шаг сессии, action: str - действие, before/after: Mapping | None -
    #             параметры до и после, session_id: str | None, correlation_id: str | None,
    #             event_id: str | None - идентификатор идемпотентности }
    #   OUTPUTS: { dict | None - записанное событие или None, если писать не стали }
    #   SIDE_EFFECTS: [пишет строку в файл журнала]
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
        """Записать событие; повтор с тем же event_id не создаёт вторую строку."""
        if not self.enabled:
            return None
        try:
            self._load()
            session = clean_value(session_id) or clean_value(correlation_id) or "unknown"
            identity = clean_value(event_id)
            if identity and identity in self._event_ids:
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
                "before": _clean_params(before),
                "after": _clean_params(after),
                "prevHash": self._prev_hash,
            }
            event["hash"] = _chain_digest(self._prev_hash, event)
            self._rotate_if_needed()
            self._write_line(event)
            self._event_ids.add(event["eventId"])
            self._seq[session] = seq
            self._prev_hash = event["hash"]
            return event
        except OSError as error:
            # Журнал не вправе ломать проверку заявки: отказ виден в логе и в признаке записи.
            log.warning("journal_write_failed", path=str(self.path), error=str(error))
            return None

    def read(self) -> tuple[dict[str, Any], ...]:
        """Прочитать события текущего файла по порядку записи."""
        events: list[dict[str, Any]] = []
        for line in self._iter_lines(self.path):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return tuple(events)

    # START_CONTRACT: JournalStore.verify
    #   PURPOSE: Проверить цепочку хешей: правка или удаление строки делает её неверной.
    #   INPUTS: {}
    #   OUTPUTS: { tuple[bool, int | None] - цела ли цепочка и номер первой сломанной строки }
    #   SIDE_EFFECTS: [none]
    # END_CONTRACT: JournalStore.verify
    def verify(self) -> tuple[bool, int | None]:
        """Целостность цепочки: индекс первой строки, где хеш не сходится."""
        prev = ""
        for index, line in enumerate(self._iter_lines(self.path)):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return False, index
            if event.get("prevHash") != prev:
                return False, index
            payload = {key: value for key, value in event.items() if key != "hash"}
            if _chain_digest(prev, payload) != event.get("hash"):
                return False, index
            prev = event["hash"]
        return True, None

    def _iter_lines(self, path: Path) -> Iterable[str]:
        if not path.exists():
            return ()
        return (line for line in path.read_text(encoding="utf-8").splitlines() if line.strip())

    def _load(self) -> None:
        """Поднять состояние из файла: идентификаторы, номера шагов и последний хеш."""
        if self._loaded:
            return
        self._loaded = True
        for event in self.read():
            identity = str(event.get("eventId") or "")
            if identity:
                self._event_ids.add(identity)
            session = str(event.get("sessionId") or "unknown")
            self._seq[session] = max(self._seq.get(session, 0), int(event.get("seq") or 0))
            self._prev_hash = str(event.get("hash") or "")

    def _write_line(self, event: Mapping[str, Any]) -> None:
        """Дописать строку с правами только владельцу: журнал не читают посторонние."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = _canonical(event) + "\n"
        descriptor = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.write(descriptor, line.encode("utf-8"))
        finally:
            os.close(descriptor)

    def _rotate_if_needed(self) -> None:
        """Ограничить размер: старые файлы сохраняются, самый старый вытесняется."""
        if not self.path.exists() or self.path.stat().st_size < self.max_bytes:
            return
        for index in range(self.keep_files - 1, 0, -1):
            older = self.path.with_name(f"{self.path.name}.{index}")
            newer = self.path.with_name(f"{self.path.name}.{index + 1}")
            if older.exists():
                if index + 1 > self.keep_files - 1:
                    older.unlink()
                else:
                    older.replace(newer)
        self.path.replace(self.path.with_name(f"{self.path.name}.1"))
        self._seq = {}
        self._event_ids = set()
        self._prev_hash = ""
        log.info("journal_rotated", path=str(self.path))


# START_CONTRACT: sessions_of
#   PURPOSE: Сгруппировать события по сессиям в порядке записи.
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
        items.sort(key=lambda item: int(item.get("seq") or 0))
    return grouped
