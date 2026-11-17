#!/usr/bin/env python3
"""Проверка durable-состояния C-001: девять модулей, девять записей верификации и три связи."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRAPH = ROOT / ".grace" / "graph" / "main.xml"
GRAPH_INDEX = ROOT / ".grace" / "graph" / "index.xml"
VERIFICATION = ROOT / ".grace" / "verification" / "main.xml"
VERIFICATION_INDEX = ROOT / ".grace" / "verification" / "index.xml"

MODULES = (
    "M-MCP-CLIENT",
    "M-MARKET-SNAPSHOT",
    "M-ACCOUNT-SNAPSHOT",
    "M-WALK-THE-BOOK",
    "M-IS-DECOMPOSITION",
    "M-EXECUTION-ALTERNATIVES",
    "M-PRETRADE-CHECKS",
    "M-CHECK-SERVICE",
    "M-CHECK-API",
)
REQUIRED_LINKS = (
    ("M-CHECK-API", "M-CHECK-SERVICE"),
    ("M-CHECK-SERVICE", "M-PRETRADE-CHECKS"),
    ("M-PRETRADE-CHECKS", "M-WALK-THE-BOOK"),
)


def direct_child(parent: ET.Element, tag: str) -> ET.Element | None:
    return next((child for child in parent if child.tag == tag), None)


def main() -> int:
    problems: list[str] = []

    graph_root = ET.parse(GRAPH).getroot()
    graph_doc = direct_child(graph_root, "GD-MAIN")
    if graph_doc is None:
        print("нет GD-MAIN в graph/main.xml", file=sys.stderr)
        return 1
    graph_modules = {child.tag: child for child in graph_doc}

    graph_index = ET.parse(GRAPH_INDEX).getroot()
    graph_owns = {
        child.tag
        for node in graph_index.iter("GD-MAIN")
        for owns in node.findall("Owns")
        for child in owns
    }

    for module_id in MODULES:
        node = graph_modules.get(module_id)
        if node is None:
            problems.append(f"граф: нет модуля {module_id}")
            continue
        path_text = (node.findtext("Path") or "").strip()
        if not path_text:
            problems.append(f"граф: у {module_id} нет Path")
        elif not (ROOT / path_text).is_file():
            problems.append(f"граф: путь {path_text} у {module_id} не существует")
        if module_id not in graph_owns:
            problems.append(f"индекс графа: {module_id} не указан в Owns")

    for source, target in REQUIRED_LINKS:
        node = graph_modules.get(source)
        if node is not None and target not in {child.tag for child in node}:
            problems.append(f"граф: нет связи {source} -> {target}")

    verification_root = ET.parse(VERIFICATION).getroot()
    verification_doc = direct_child(verification_root, "VD-MAIN")
    if verification_doc is None:
        print("нет VD-MAIN в verification/main.xml", file=sys.stderr)
        return 1
    verification_entries = {child.tag: child for child in verification_doc}

    verification_index = ET.parse(VERIFICATION_INDEX).getroot()
    verification_owns = {
        child.tag
        for node in verification_index.iter("VD-MAIN")
        for owns in node.findall("Owns")
        for child in owns
    }

    for module_id in MODULES:
        entry_id = module_id.replace("M-", "V-M-", 1)
        entry = verification_entries.get(entry_id)
        if entry is None:
            problems.append(f"верификация: нет записи {entry_id}")
            continue
        command = (entry.findtext("Command") or "").strip()
        if not command.startswith("cd backend && pytest"):
            problems.append(f"верификация: у {entry_id} нет команды pytest")
        if not entry.findall("Scenario"):
            problems.append(f"верификация: у {entry_id} нет Scenario")
        if entry_id not in verification_owns:
            problems.append(f"индекс верификации: {entry_id} не указан в Owns")

    if problems:
        print("проблемы durable-состояния:", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 1

    print(f"модулей: {len(MODULES)}, записей верификации: {len(MODULES)}, обязательных связей: {len(REQUIRED_LINKS)}")
    print("все пути Owns существуют, команды pytest и Scenario на месте")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
