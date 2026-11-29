#!/usr/bin/env python3
"""Ворота Tailwind: разметка живёт на токенах и на классах, которые сборщик видит.

Правило из ADR-0027: утилита с произвольным значением допустима, только если для метрики
ещё нет токена, и тогда токен добавляется в `frontend/src/styles/theme.css` первым. Скрипт
ловит `bg-[...]`, `text-[...]`, `w-[...]` и подобное в классах фронтенда, чтобы правило не
держалось на честном слове.

Второе правило — про извлечение классов: Tailwind ищет имена утилит в тексте файла, поэтому
`pr-1.5${error ? ...}` он читает как одно слово и класс в сборку не попадает (`pr-1.5` терялся,
и степперы прилипали к краю поля). Перед интерполяцией нужен пробел.

Запуск: python3 scripts/check_tailwind_tokens.py
Ворота падают (код 1) на находке и печатают файл со строкой.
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
# Утилита, приклеенная к интерполяции: имя класса заканчивается прямо на ${
GLUED = re.compile(r"([A-Za-z_][A-Za-z0-9_:@.-]*[A-Za-z0-9_-])\$\{")
SKIP = ("/styles/", ".test.", ".css")


def main() -> int:
    found: list[tuple[Path, int, str, str]] = []
    for path in sorted(SRC.rglob("*.tsx")) + sorted(SRC.rglob("*.ts")):
        text = str(path)
        if any(marker in text for marker in SKIP):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not CLASS_HINT.search(line):
                continue
            match = ARBITRARY.search(line)
            if match:
                found.append((path.relative_to(ROOT), number, "произвольное значение", match.group(0).strip()))
            glued = GLUED.search(line)
            # Обычный CSS проекта (check-card__flag--critical, ui-badge) сборщик Tailwind не ищет:
            # его имена живут в HintCard.css и ui.css, поэтому такие классы не проверяем.
            if glued and "_" not in glued.group(1) and not glued.group(1).startswith("ui-"):
                found.append((path.relative_to(ROOT), number, "класс приклеен к интерполяции", glued.group(1)))

    if not found:
        print("Разметка чиста: произвольных значений нет, классы не приклеены к интерполяции.")
        return 0

    print("Замечания к классам Tailwind:")
    for path, number, kind, snippet in found:
        print(f"  {path}:{number} — {kind}: {snippet}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
