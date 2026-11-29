#!/usr/bin/env python3
"""Ворота структуры фронтенда: каталоги, публичный API и направление импортов.

Правило — ADR-0028. Коротко: `components/ui` — единственный дом переиспользуемых примитивов,
`components/<фича>` — фича с `index.ts` как публичным API, общий для фич код живёт в `src/lib`,
зависимости идут только вниз, а импорт во внутренности чужого каталога запрещён.

Почему ворота, а не договорённость: структура фронта держалась на честном слове, поэтому C-023
завёл второй каталог примитивов (`components/overlay`) и импорт `order` → `hint/format` в обход
barrel'а. Договорённость без проверки воспроизводится ровно до следующего изменения.

Проверяемые правила:
  R1  в `components/` нет файлов на верхнем уровне — всё живёт в каталогах;
  R2  у каждого каталога в `components/` есть `index.ts`: нет — это не фича с публичным API,
      а свалка (так и появился `overlay` из одного файла);
  R3  снаружи импорт идёт только на `index.ts` каталога, а не вглубь него;
  R4  `src/lib`, `src/domain`, `src/hooks`, `src/api` не зависят от `src/components` (вверх нельзя);
  R5  `components/ui` — лист: примитивы не зависят от фич;
  R6  имена каталогов в `components` — строчные через дефис.

Запуск:
  python3 scripts/check_frontend_structure.py            # проверить дерево репозитория
  python3 scripts/check_frontend_structure.py --self-test  # проверить сами ворота на копии-ловушке
"""

import argparse
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src"
COMPONENTS = SRC / "components"
UI = "ui"
LAYERS = ("lib", "domain", "hooks", "api")
FEATURE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
IMPORT = re.compile(r"""\b(?:from|import)\s*\(?\s*["']([^"']+)["']""")
SOURCE_SUFFIXES = (".ts", ".tsx")
SKIP_PARTS = ("node_modules", "dist")

RULES = {
    "R1": "файл на верхнем уровне components",
    "R2": "каталог без index.ts",
    "R3": "импорт вглубь чужого каталога",
    "R4": "зависимость слоя вверх, к components",
    "R5": "примитивы зависят от фичи",
    "R6": "имя каталога не строчное через дефис",
}


@dataclass(frozen=True)
class Finding:
    rule: str
    path: Path
    line: int
    detail: str


def owner(path: Path, components: Path) -> str | None:
    """Каталог верхнего уровня внутри components, которому принадлежит путь."""
    try:
        relative = path.relative_to(components)
    except ValueError:
        return None
    return relative.parts[0] if relative.parts else None


def sources(src: Path):
    for path in sorted(src.rglob("*")):
        if path.suffix not in SOURCE_SUFFIXES or not path.is_file():
            continue
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        yield path


def check_layout(components: Path) -> list[Finding]:
    findings: list[Finding] = []
    if not components.is_dir():
        return [Finding("R1", components, 1, "каталога components нет")]
    for child in sorted(components.iterdir()):
        if child.is_file():
            findings.append(Finding("R1", child, 1, "компонент лежит вне каталога фичи"))
            continue
        if not FEATURE_NAME.match(child.name):
            findings.append(
                Finding("R6", child, 1, f"имя {child.name!r} не строчное-через-дефис")
            )
        if not (child / "index.ts").is_file():
            findings.append(
                Finding("R2", child, 1, "нет index.ts: фича без публичного API или свалка компонентов")
            )
    return findings


def check_imports(src: Path, components: Path) -> list[Finding]:
    findings: list[Finding] = []
    layers = {src / name for name in LAYERS}
    for path in sources(src):
        inside_components = owner(path, components) is not None
        in_layer = any(layer in path.parents for layer in layers)
        if not inside_components and not in_layer:
            continue
        source_owner = owner(path, components)
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for target in IMPORT.findall(line):
                if not target.startswith("."):
                    continue
                resolved = (path.parent / target).resolve()
                target_owner = owner(resolved, components)
                if target_owner is None:
                    continue
                if in_layer:
                    findings.append(
                        Finding("R4", path, number, f"{target}: слой зависит от components")
                    )
                    continue
                if target_owner == source_owner:
                    continue
                if source_owner == UI:
                    findings.append(
                        Finding("R5", path, number, f"{target}: примитив зависит от фичи {target_owner}")
                    )
                    continue
                barrel = resolved == components / target_owner
                explicit_index = resolved == components / target_owner / "index"
                if not (barrel or explicit_index):
                    findings.append(
                        Finding(
                            "R3",
                            path,
                            number,
                            f"{target}: только через {target_owner}/index.ts",
                        )
                    )
    return findings


def check(src: Path) -> list[Finding]:
    return check_layout(src / "components") + check_imports(src, src / "components")


def report(findings: list[Finding], root: Path) -> None:
    print("Замечания к структуре фронтенда (ADR-0028):")
    for finding in findings:
        try:
            shown = finding.path.relative_to(root)
        except ValueError:
            shown = finding.path
        print(f"  {shown}:{finding.line} — [{finding.rule}] {RULES[finding.rule]}: {finding.detail}")


# Файлы-ловушки для самопроверки: каждая ловушка нарушает ровно одно правило,
# а дерево-эталон ниже — ни одного.
SELF_TEST = {
    "components/loose.tsx": "export const loose = 1;\n",
    "components/overlay/Sheet.tsx": "export default function Sheet() { return null; }\n",
    "components/order/index.ts": 'export { default } from "./OrderScreen";\n',
    "components/order/OrderScreen.tsx": (
        'import { formatLots } from "../hint/format";\n'
        "export default function OrderScreen() { return formatLots(1); }\n"
    ),
    "components/hint/index.ts": "export const hint = 1;\n",
    "components/hint/format.ts": "export const formatLots = (n: number) => `${n}`;\n",
    "components/BadName/index.ts": "export const bad = 1;\n",
    "components/ui/index.ts": "export const ui = 1;\n",
    "lib/format.ts": 'import { ui } from "../components/ui";\nexport const format = () => ui;\n',
}
SELF_TEST_EXPECTED = set(RULES)


def _build(root: Path, files: dict[str, str]) -> Path:
    src = root / "src"
    for relative, content in files.items():
        path = src / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return src


# Дерево-эталон: ни одного нарушения. Нужно, чтобы ворота не только ловили, но и молчали.
SELF_TEST_CLEAN = {
    "components/ui/index.ts": 'export { default as Badge } from "./Badge";\n',
    "components/ui/Badge.tsx": "export default function Badge() { return null; }\n",
    "components/order/index.ts": 'export { default } from "./OrderScreen";\n',
    "components/order/OrderScreen.tsx": (
        'import { formatLots } from "../../lib/format";\n'
        'import { Badge } from "../ui";\n'
        "export default function OrderScreen() { return [formatLots(1), Badge]; }\n"
    ),
    "components/order/fields/PriceField.tsx": "export const PriceField = () => null;\n",
    "lib/format.ts": "export const formatLots = (n: number) => `${n}`;\n",
    "hooks/useThing.ts": 'import { formatLots } from "../lib/format";\nexport const useThing = () => formatLots(1);\n',
}


def self_test() -> int:
    """Строит деревья-ловушки и проверяет, что каждое правило срабатывает, а чистое дерево молчит."""
    with tempfile.TemporaryDirectory(prefix="fe-structure-") as tmp:
        traps = _build(Path(tmp) / "traps", SELF_TEST)
        caught = {finding.rule for finding in check(traps)}

        # R5: примитив, зависящий от фичи, живёт в отдельном дереве — иначе он
        # поймал бы R3 и доказательство перестало быть про одно правило.
        ui_file = traps / "components/ui/Badge.tsx"
        ui_file.write_text('import { hint } from "../hint";\nexport const badge = hint;\n', encoding="utf-8")
        caught.add(next(f.rule for f in check(traps) if f.rule == "R5"))
        ui_file.unlink()

        missing = SELF_TEST_EXPECTED - caught
        extra = caught - SELF_TEST_EXPECTED
        for rule in sorted(caught):
            print(f"  ловушка поймана: [{rule}] {RULES[rule]}")
        if missing or extra:
            print(f"Ворота не работают: не поймано {sorted(missing)}, лишнее {sorted(extra)}")
            return 1

        clean = check(_build(Path(tmp) / "clean", SELF_TEST_CLEAN))
        if clean:
            report(clean, Path(tmp) / "clean")
            print("Ворота ложно срабатывают на дереве без нарушений.")
            return 1

        print("Самопроверка: все шесть правил ловят своё нарушение, дерево без нарушений — 0 находок.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=SRC, help="каталог frontend/src")
    parser.add_argument("--self-test", action="store_true", help="проверить сами ворота на ловушках")
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    findings = check(args.src)
    if not findings:
        print("Структура фронтенда соответствует ADR-0028: посторонних каталогов и импортов вглубь нет.")
        return 0
    report(findings, args.src)
    return 1


if __name__ == "__main__":
    sys.exit(main())
