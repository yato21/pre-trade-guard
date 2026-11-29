#!/usr/bin/env python3
"""Ворота Tailwind: в разметке нет произвольных значений вместо токенов.

Правило из ADR-0027: утилита с произвольным значением допустима, только если для метрики
ещё нет токена, и тогда токен добавляется в `frontend/src/styles/theme.css` первым. Скрипт
ловит `bg-[...]`, `text-[...]`, `w-[...]` и подобное в классах фронтенда, чтобы правило не
держалось на честном слове.

Запуск: python3 scripts/check_tailwind_tokens.py
Ворота падают (код 1) на первой находке и печатают файл со строкой.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src"

# Утилита с квадратной скобкой: bg-[#fff], text-[11px], w-[320px], grid-cols-[1fr_2fr]
ARBITRARY = re.compile(r"(?:^|[\s\"'`{])(?:[a-z-]+:)*[a-z][a-z0-9-]*-\[[^\]]+\]")
# Классы ищутся только там, где они объявлены: className, clsx-подобные вызовы и шаблоны.
CLASS_HINT = re.compile(r"className|classList|\bclsx\b|cn\(")
SKIP = ("/styles/", ".test.", ".css")


def main() -> int:
    found: list[tuple[Path, int, str]] = []
    for path in sorted(SRC.rglob("*.tsx")) + sorted(SRC.rglob("*.ts")):
        text = str(path)
        if any(marker in text for marker in SKIP):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not CLASS_HINT.search(line):
                continue
            match = ARBITRARY.search(line)
            if match:
                found.append((path.relative_to(ROOT), number, match.group(0).strip()))

    if not found:
        print("Произвольных значений Tailwind нет: разметка живёт на токенах.")
        return 0

    print("Произвольные значения вместо токенов (добавьте токен в theme.css или возьмите существующий):")
    for path, number, snippet in found:
        print(f"  {path}:{number} — {snippet}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
