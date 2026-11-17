#!/usr/bin/env python3
"""Проверить durable-состояние C-002: модули, верификацию и обязательные ссылки."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRAPH = ROOT / ".grace" / "graph" / "main.xml"
VERIFICATION = ROOT / ".grace" / "verification" / "main.xml"

REQUIRED_LINKS = (
    ("M-CHECK-UI", "M-CHECK-API"),
    ("M-ORDER-SEND", "M-CHECK-SERVICE"),
    ("M-ORDER-SEND", "M-MCP-CLIENT"),
)


def main() -> int:
    problems: list[str] = []
    graph = ET.parse(GRAPH).getroot()
    docs = {child.tag: child for child in graph if child.tag.startswith("GD-")}
    main = docs.get("GD-MAIN")
    if main is None:
        problems.append("нет GD-MAIN в graph/main.xml")
        main = ET.Element("GD-MAIN")
    modules = {child.tag: child for child in main if child.tag.startswith("M-")}

    for name, path in (("M-ORDER-SEND", "backend/app/orders/send.py"), ("M-CHECK-UI", "frontend/src")):
        module = modules.get(name)
        if module is None:
            problems.append(f"нет модуля {name}")
            continue
        declared = module.findtext("Path")
        if declared != path:
            problems.append(f"{name}: Path {declared!r} вместо {path!r}")
        if not module.findtext("Summary"):
            problems.append(f"{name}: пустой Summary")

    for source, target in REQUIRED_LINKS:
        module = modules.get(source)
        if module is None or module.find(target) is None:
            problems.append(f"нет ссылки {source} -> {target}")

    verification = ET.parse(VERIFICATION).getroot()
    vdocs = {child.tag: child for child in verification if child.tag.startswith("VD-")}
    vmain = vdocs.get("VD-MAIN")
    if vmain is None:
        problems.append("нет VD-MAIN в verification/main.xml")
        vmain = ET.Element("VD-MAIN")
    entries = {child.tag: child for child in vmain if child.tag.startswith("V-M-")}

    for name, marker in (("V-M-ORDER-SEND", "test_order_service.py"), ("V-M-CHECK-UI", "vitest")):
        entry = entries.get(name)
        if entry is None:
            problems.append(f"нет записи {name}")
            continue
        if entry.findtext("Priority") != "critical":
            problems.append(f"{name}: приоритет не critical")
        command = entry.findtext("Command") or ""
        if marker not in command:
            problems.append(f"{name}: команда не содержит {marker}")
        if not entry.findall("Scenario"):
            problems.append(f"{name}: нет сценариев")
        if not entry.findall("TestFiles/File"):
            problems.append(f"{name}: нет TestFiles")

    if problems:
        print("Durable C-002 неполон:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print("Durable C-002 в порядке: 2 модуля, 2 записи верификации, 3 ссылки.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
