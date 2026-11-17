#!/usr/bin/env python3
"""Запрет рекомендательных формулировок в коде экрана и шаблонах ответов."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = (ROOT / "frontend" / "src", ROOT / "backend" / "app")
FORBIDDEN = (
    r"рекомендуем",
    r"рекомендуется",
    r"\bстоит\b",
    r"лучше купить",
    r"стоит подождать",
)
PATTERN = re.compile("|".join(FORBIDDEN), re.IGNORECASE)
SUFFIXES = {".ts", ".tsx", ".py", ".json", ".html", ".css"}


def main() -> int:
    hits: list[str] = []
    for target in TARGETS:
        for path in sorted(target.rglob("*")):
            if not path.is_file() or path.suffix not in SUFFIXES:
                continue
            if "node_modules" in path.parts or "test" in path.stem:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
                if PATTERN.search(line):
                    hits.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:120]}")
    if hits:
        print("Найдены рекомендательные формулировки:", file=sys.stderr)
        for hit in hits:
            print(f"  {hit}", file=sys.stderr)
        return 1
    print(f"Рекомендательных формулировок нет: проверено {len(TARGETS)} каталога.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
