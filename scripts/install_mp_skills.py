#!/usr/bin/env python3
"""Установка выбранных скиллов mattpocock/skills с адаптацией под GRACE.

Копирует 10 скиллов из upstream в .dsh/skills и накладывает правки из PATCHES,
REPLACE_ALL и APPEND ниже. Повторный запуск обновляет набор целиком и перезаписывает
ручные правки, поэтому менять тексты скиллов нужно здесь, а не в .dsh/skills.
tdd и diagnosing-bugs не ставятся: они дублируют гейты GRACE.

usage: python3 scripts/install_mp_skills.py [--dry-run]
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = "https://github.com/mattpocock/skills.git"
ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / ".dsh" / "skills"

# (путь в upstream, имя в .dsh/skills)
SKILLS = [
    ("skills/engineering/research", "research"),
    ("skills/engineering/pr", "pr"),
    ("skills/engineering/wizard", "wizard"),
    ("skills/engineering/prototype", "prototype"),
    ("skills/engineering/code-review", "code-review"),
    ("skills/engineering/codebase-design", "codebase-design"),
    ("skills/engineering/domain-modeling", "domain-modeling"),
    ("skills/productivity/handoff", "handoff"),
    ("skills/productivity/to-questionnaire", "to-questionnaire"),
    ("skills/productivity/wait-what", "wait-what"),
]

PATCHES = {
    "code-review/SKILL.md": [
        ("The issue tracker should have been provided to you. If not, tell the user to run `/setup-matt-pocock-skills`.",
         "Источник спеки — GRACE change bundle в `.grace/changes/`; внешний трекер в этом проекте не используется."),
        ("1. Issue references in the commit messages (`#123`, `Closes #45`, GitLab `!67`, etc.), fetched via the workflow in the tracker doc.",
         "1. Активный GRACE bundle: `.grace/changes/active/C-*/spec.xml` (и `design-context.xml` рядом). Если активного нет — последний `.grace/changes/archive/C-*/spec.xml`."),
        ("When `CODING_STANDARDS.md` or `CONTRIBUTING.md` exists, it must be on the list.",
         "When `CODING_STANDARDS.md` or `CONTRIBUTING.md` exists, it must be on the list. В GRACE-проекте первичный источник стандартов — `.grace/context/principles.xml`, затем `docs/product.md`; `GLOSSARY.md` даёт терминологию, но не правила."),
    ],
    "prototype/SKILL.md": [
        ("leave a context pointer to that branch on the implementation issue. Capture the answer too (the verdict and the question it settled) in the issue or a commit.",
         "leave a pointer to that branch in the GRACE change bundle (`design-context.xml`) или в сообщении коммита. Capture the answer too (the verdict and the question it settled)."),
    ],
    "handoff/SKILL.md": [
        ("disable-model-invocation: true\n", ""),
    ],
    "to-questionnaire/SKILL.md": [
        ("disable-model-invocation: true\n", ""),
        ("Write it to `to-questionnaire-<slug>.md` in the current directory (slug from the topic) and report the path.",
         "Write it to `docs/questions/to-questionnaire-<slug>.md` (slug from the topic; create the directory if it does not exist) and report the path."),
    ],
    "wait-what/SKILL.md": [
        ("disable-model-invocation: true\n", ""),
    ],
}

REPLACE_ALL = {
    "domain-modeling/SKILL.md": [("docs/adr/", "docs/decisions/")],
    "domain-modeling/ADR-FORMAT.md": [("docs/adr/", "docs/decisions/")],
}

APPEND = {
    "domain-modeling/SKILL.md": "\n## Границы с GRACE\n\n`GLOSSARY.md` и `docs/decisions/` — вспомогательные документы. Они не заменяют `.grace/context/*.xml` и не являются источником требований. Если решение меняет требование, принцип или границу модуля, оно проходит через GRACE change lifecycle (`grace-spec` → `grace-plan` → `grace-execute`), а запись в ADR остаётся пояснением к нему.\n",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="только отчёт, без записи")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "mp"
        print(f"клонирую {REPO}")
        subprocess.run(["git", "clone", "-q", "--depth", "1", REPO, str(src)], check=True)

        missing = [p for p, _ in SKILLS if not (src / p / "SKILL.md").exists()]
        if missing:
            print("нет в upstream: " + ", ".join(missing), file=sys.stderr)
            return 1

        for rel, name in SKILLS:
            target = DEST / name
            print(f"{'[dry] ' if args.dry_run else ''}ставлю {name}")
            if args.dry_run:
                continue
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(src / rel, target)

        if args.dry_run:
            return 0

        for rel, pairs in PATCHES.items():
            path = DEST / rel
            text = path.read_text(encoding="utf-8")
            for old, new in pairs:
                if old not in text:
                    print(f"ПРАВКА НЕ ПРИМЕНИЛАСЬ в {rel}: {old[:60]!r}", file=sys.stderr)
                    return 1
                text = text.replace(old, new, 1)
            path.write_text(text, encoding="utf-8")
            print(f"пропатчен {rel}")

        for rel, pairs in REPLACE_ALL.items():
            path = DEST / rel
            text = path.read_text(encoding="utf-8")
            for old, new in pairs:
                text = text.replace(old, new)
            path.write_text(text, encoding="utf-8")
            print(f"заменены пути в {rel}")

        for rel, extra in APPEND.items():
            path = DEST / rel
            text = path.read_text(encoding="utf-8").rstrip()
            path.write_text(text + "\n" + extra, encoding="utf-8")
            print(f"дополнен {rel}")

    print(f"готово: {len(SKILLS)} скиллов в {DEST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
