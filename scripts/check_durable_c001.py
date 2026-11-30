#!/usr/bin/env python3
"""Проверка durable-состояния C-001 и целей `LINKS` во всех governed-файлах.

Первая часть — исторический гейт C-001: девять модулей, девять записей верификации и три связи.
Вторая часть — проверка ссылок: каждая цель `M-*` из `LINKS` обязана быть в графе, каждая
`V-M-*` — в верификации. Режим `--self-test` убеждается на временном дереве, что битая ссылка
действительно даёт ошибку, и не трогает репозиторий.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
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

# Governed-файлы: только каталоги приложения, где живут семантические якоря.
GOVERNED_DIRS = ("backend/app", "frontend/src", "tools/collector")
GOVERNED_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx"}
ANCHOR_START = ("START_MODULE_CONTRACT", "START_MODULE_MAP")
ANCHOR_END = ("END_MODULE_CONTRACT", "END_MODULE_MAP")
# V-M-* проверяем первым, иначе M-* совпадёт внутри V-M-*; lookbehind запрещает такой разрез.
LINK_TARGET = re.compile(r"(?<![\w-])(V-M-[A-Z0-9][A-Z0-9-]*|M-[A-Z0-9][A-Z0-9-]*)")


def direct_child(parent: ET.Element, tag: str) -> ET.Element | None:
    return next((child for child in parent if child.tag == tag), None)


def graph_and_verification_ids() -> tuple[set[str], set[str]]:
    graph_root = ET.parse(GRAPH).getroot()
    graph_doc = direct_child(graph_root, "GD-MAIN")
    if graph_doc is None:
        raise SystemExit("нет GD-MAIN в graph/main.xml")
    verification_root = ET.parse(VERIFICATION).getroot()
    verification_doc = direct_child(verification_root, "VD-MAIN")
    if verification_doc is None:
        raise SystemExit("нет VD-MAIN в verification/main.xml")
    return {child.tag for child in graph_doc}, {child.tag for child in verification_doc}


def links_in_anchors(text: str) -> list[tuple[int, str]]:
    """Цели `LINKS` только из блоков MODULE_CONTRACT и MODULE_MAP, с номерами строк."""
    targets: list[tuple[int, str]] = []
    inside = False
    for number, line in enumerate(text.splitlines(), start=1):
        if any(marker in line for marker in ANCHOR_START):
            inside = True
            continue
        if any(marker in line for marker in ANCHOR_END):
            inside = False
            continue
        if not inside or "LINKS:" not in line:
            continue
        for match in LINK_TARGET.finditer(line.split("LINKS:", 1)[1]):
            targets.append((number, match.group(1)))
    return targets


def governed_link_files(root: Path) -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    for relative in GOVERNED_DIRS:
        base = root / relative
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in GOVERNED_SUFFIXES:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if not any(marker in text for marker in ANCHOR_START):
                continue
            files.append((path, text))
    return files


def link_problems(root: Path, graph_ids: set[str], verification_ids: set[str]) -> tuple[list[str], int, int]:
    """Проверить цели `LINKS` во всех файлах с якорями под `root`."""
    problems: list[str] = []
    files = 0
    targets = 0
    for path, text in governed_link_files(root):
        found = links_in_anchors(text)
        if not found:
            continue
        files += 1
        for number, target in found:
            targets += 1
            location = f"{path.relative_to(root).as_posix()}:{number}"
            if target.startswith("V-M-"):
                if target not in verification_ids:
                    problems.append(f"{location}: цель LINKS {target} отсутствует в verification")
            elif target not in graph_ids:
                problems.append(f"{location}: цель LINKS {target} отсутствует в graph")
    return problems, files, targets


def self_test(graph_ids: set[str], verification_ids: set[str]) -> int:
    """Битая ссылка во временном дереве обязана дать ошибку; рабочее дерево не меняется."""
    with tempfile.TemporaryDirectory(prefix="c030-links-") as temporary:
        root = Path(temporary)
        broken = root / "backend" / "app" / "broken_module.py"
        broken.parent.mkdir(parents=True)
        broken.write_text(
            "# START_MODULE_CONTRACT\n"
            "#   PURPOSE: временная битая ссылка\n"
            "#   LINKS: M-C030-MISSING, V-M-C030-MISSING\n"
            "# END_MODULE_CONTRACT\n",
            encoding="utf-8",
        )
        problems, _, _ = link_problems(root, graph_ids, verification_ids)
        for problem in problems:
            print(problem)
        if len(problems) != 2:
            print(f"самопроверка провалена: ожидалось 2 ошибки, получено {len(problems)}", file=sys.stderr)
            return 1

        good = root / "backend" / "app" / "good_module.py"
        broken.unlink()
        good.write_text(
            "# START_MODULE_CONTRACT\n"
            "#   PURPOSE: временная верная ссылка\n"
            "#   LINKS: M-CHECK-API, V-M-CHECK-API\n"
            "# END_MODULE_CONTRACT\n",
            encoding="utf-8",
        )
        clean_problems, _, _ = link_problems(root, graph_ids, verification_ids)
        if clean_problems:
            for problem in clean_problems:
                print(problem)
            print("самопроверка провалена: верная ссылка дала ошибку", file=sys.stderr)
            return 1

    print("самопроверка: битая ссылка даёт ошибку (graph и verification), верная — нет")
    print("временное дерево удалено, репозиторий не изменялся")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="проверить, что проверка LINKS падает на битой ссылке во временном дереве",
    )
    arguments = parser.parse_args(argv)
    graph_ids, verification_ids = graph_and_verification_ids()

    if arguments.self_test:
        return self_test(graph_ids, verification_ids)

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

    link_issues, link_files, link_targets = link_problems(ROOT, graph_ids, verification_ids)
    problems.extend(link_issues)

    if problems:
        print("проблемы durable-состояния:", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 1

    print(f"модулей: {len(MODULES)}, записей верификации: {len(MODULES)}, обязательных связей: {len(REQUIRED_LINKS)}")
    print(f"LINKS: файлов с якорями {link_files}, целей {link_targets}, битых 0")
    print("все пути Owns существуют, команды pytest и Scenario на месте")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())