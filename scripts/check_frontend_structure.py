#!/usr/bin/env python3
"""Ворота структуры фронтенда: каталоги, публичный API, алиасы и направление импортов.

Правило — ADR-0029 (и его основание: docs/research/frontend-structure.md). Коротко:
`components/ui` — кит примитивов (файл и есть единица API, barrel не нужен),
`components/<фича>` — фича с `index.ts` как публичным API, общий код и общие данные — в `lib`,
домен — в `domain`, зависимости идут только вниз, а за пределы своей области выходят только
через алиас `@/` — глубокие относительные импорты запрещены.

Почему ворота, а не договорённость: структура уже один раз держалась на честном слове, и этого
хватило для второго каталога примитивов и импорта в чужие внутренности. Второе: сам TypeScript
не проверяет алиасы на рантайме («appear to work in TypeScript but will crash at runtime»),
поэтому конфигурацию из двух мест надо стеречь отдельно.

Проверяемые правила:
  R1  в `components/` нет файлов на верхнем уровне — всё живёт в каталогах;
  R2  у каждой фичи есть `index.ts` (у `ui` его нет: файл-примитив и есть его API);
  R3  снаружи фичи — только её `index.ts`; `components/ui/<Файл>` импортируется напрямую;
  R4  `src/lib`, `src/domain`, `src/hooks`, `src/api` не зависят от `src/components`;
  R5  `components/ui` — лист: примитивы не зависят от фич;
  R6  имена каталогов в `components` — строчные через дефис;
  R7  относительный импорт не глубже одного уровня: `./x` и `../x` можно, `../../` — нет;
  R8  форматтеры живут только в `lib/format.ts`: в `components` нет файлов `format*.ts`.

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
ALIAS = "@/"
LAYERS = ("lib", "domain", "hooks", "api")
FEATURE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
FORMAT_FILE = re.compile(r"^format.*\.ts$")
IMPORT = re.compile(r"""\b(?:from|import)\s*\(?\s*["']([^"']+)["']""")
SOURCE_SUFFIXES = (".ts", ".tsx")
SKIP_PARTS = ("node_modules", "dist")

RULES = {
    "R1": "файл на верхнем уровне components",
    "R2": "у фичи нет index.ts",
    "R3": "импорт вглубь чужой фичи",
    "R4": "зависимость слоя вверх, к components",
    "R5": "примитивы зависят от фичи",
    "R6": "имя каталога не строчное через дефис",
    "R7": "глубокий относительный импорт вместо @/",
    "R8": "форматтер внутри components, а не в lib/format.ts",
}


@dataclass(frozen=True)
class Finding:
    rule: str
    path: Path
    line: int
    detail: str


def owner(path: Path, components: Path) -> str | None:
    """Область внутри components, которой принадлежит путь (`ui` или имя фичи)."""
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


def resolve(source: Path, specifier: str, src: Path) -> Path | None:
    """Путь импорта без расширения; `None` — внешний пакет."""
    if specifier.startswith(ALIAS):
        return src / specifier[len(ALIAS) :]
    if specifier.startswith("."):
        return (source.parent / specifier).resolve()
    return None


def check_layout(src: Path) -> list[Finding]:
    findings: list[Finding] = []
    components = src / "components"
    if not components.is_dir():
        return [Finding("R1", components, 1, "каталога components нет")]
    for child in sorted(components.iterdir()):
        if child.is_file():
            findings.append(Finding("R1", child, 1, "компонент лежит вне каталога фичи"))
            continue
        if not FEATURE_NAME.match(child.name):
            findings.append(Finding("R6", child, 1, f"имя {child.name!r} не строчное-через-дефис"))
        if child.name != UI and not (child / "index.ts").is_file():
            findings.append(Finding("R2", child, 1, "нет index.ts: фича без публичного API"))
    for path in sources(src):
        if owner(path, components) is not None and FORMAT_FILE.match(path.name):
            findings.append(
                Finding("R8", path, 1, "форматтеры живут в lib/format.ts (ADR-0029)")
            )
    return findings


def check_imports(src: Path) -> list[Finding]:
    findings: list[Finding] = []
    components = src / "components"
    layers = {src / name for name in LAYERS}
    for path in sources(src):
        source_owner = owner(path, components)
        in_layer = any(layer in path.parents for layer in layers)
        if source_owner is None and not in_layer:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for specifier in IMPORT.findall(line):
                if specifier.startswith("../..") and not in_layer:
                    findings.append(
                        Finding("R7", path, number, f"{specifier}: за пределы области — через @/")
                    )
                target = resolve(path, specifier, src)
                if target is None:
                    continue
                target_owner = owner(target, components)
                if target_owner is None:
                    continue
                if in_layer:
                    findings.append(Finding("R4", path, number, f"{specifier}: слой зависит от components"))
                    continue
                if target_owner == source_owner:
                    continue
                if target_owner == UI:
                    continue  # кит: файл-примитив и есть единица API
                if source_owner == UI:
                    findings.append(
                        Finding("R5", path, number, f"{specifier}: примитив зависит от фичи {target_owner}")
                    )
                    continue
                barrel = target == components / target_owner
                explicit_index = target == components / target_owner / "index"
                if not (barrel or explicit_index):
                    findings.append(
                        Finding("R3", path, number, f"{specifier}: только через {target_owner}/index.ts")
                    )
    return findings


def check(src: Path) -> list[Finding]:
    return check_layout(src) + check_imports(src)


def report(findings: list[Finding], root: Path) -> None:
    print("Замечания к структуре фронтенда (ADR-0029):")
    for finding in findings:
        try:
            shown = finding.path.relative_to(root)
        except ValueError:
            shown = finding.path
        print(f"  {shown}:{finding.line} — [{finding.rule}] {RULES[finding.rule]}: {finding.detail}")


def _build(root: Path, files: dict[str, str]) -> Path:
    src = root / "src"
    for relative, content in files.items():
        path = src / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return src


# Дерево-ловушка: каждый файл нарушает ровно одно правило.
SELF_TEST_TRAPS = {
    "components/loose.tsx": "export const loose = 1;\n",
    "components/overlay/Sheet.tsx": "export default function Sheet() { return null; }\n",
    "components/BadName/index.ts": "export const bad = 1;\n",
    "components/hint/index.ts": "export const hint = 1;\n",
    "components/hint/format.ts": "export const formatLots = (n: number) => `${n}`;\n",
    "components/order/index.ts": 'export { default } from "./OrderScreen";\n',
    "components/order/OrderScreen.tsx": (
        'import { formatLots } from "../hint/format";\n'
        "export default function OrderScreen() { return formatLots(1); }\n"
    ),
    "components/order/Deep.tsx": (
        'import { formatLots } from "../../lib/format";\n'
        "export const deep = formatLots;\n"
    ),
    "components/ui/Badge.tsx": "export default function Badge() { return null; }\n",
    "lib/format.ts": 'import { Badge } from "../components/ui/Badge";\nexport const format = () => Badge;\n',
}

# Дерево без нарушений: проверяем, что ворота молчат. Здесь `ui` без `index.ts`,
# импорты через `@/` и один относительный импорт внутри своей фичи.
SELF_TEST_CLEAN = {
    "components/ui/Badge.tsx": "export default function Badge() { return null; }\n",
    "components/ui/Sheet.tsx": 'import { useThing } from "@/hooks/useThing";\nexport const Sheet = useThing;\n',
    "components/order/index.ts": 'export { default } from "./OrderScreen";\n',
    "components/order/OrderScreen.tsx": (
        'import { formatLots } from "@/lib/format";\n'
        'import Badge from "@/components/ui/Badge";\n'
        'import CtaBar from "./CtaBar";\n'
        "export default function OrderScreen() { return [formatLots(1), Badge, CtaBar]; }\n"
    ),
    "components/order/CtaBar.tsx": "export default function CtaBar() { return null; }\n",
    "components/order/fields/PriceField.tsx": "export const PriceField = () => null;\n",
    "lib/format.ts": "export const formatLots = (n: number) => `${n}`;\n",
    "hooks/useThing.ts": 'import { formatLots } from "@/lib/format";\nexport const useThing = () => formatLots(1);\n',
}


def self_test() -> int:
    """Проверяет, что каждое правило срабатывает и что дерево без нарушений молчит."""
    expected = set(RULES)
    with tempfile.TemporaryDirectory(prefix="fe-structure-") as tmp:
        caught = {finding.rule for finding in check(_build(Path(tmp) / "traps", SELF_TEST_TRAPS))}
        # R5 ищем в отдельном дереве: иначе ловушка нарушает и R3, и доказательство теряет точность.
        with tempfile.TemporaryDirectory(prefix="fe-structure-r5-") as tmp5:
            clean = _build(Path(tmp5) / "clean", SELF_TEST_CLEAN)
            badge = clean / "components/ui/Badge.tsx"
            badge.write_text('import { hint } from "@/components/hint";\nexport const badge = hint;\n', encoding="utf-8")
            caught.add(next(f.rule for f in check(clean) if f.rule == "R5"))

        for rule in sorted(caught):
            print(f"  ловушка поймана: [{rule}] {RULES[rule]}")
        missing = expected - caught
        extra = caught - expected
        if missing or extra:
            print(f"Ворота не работают: не поймано {sorted(missing)}, лишнее {sorted(extra)}")
            return 1

        clean_findings = check(_build(Path(tmp) / "clean", SELF_TEST_CLEAN))
        if clean_findings:
            report(clean_findings, Path(tmp) / "clean")
            print("Ворота ложно срабатывают на дереве без нарушений.")
            return 1

        print(
            f"Самопроверка: все {len(expected)} правил ловят своё нарушение, "
            "дерево без нарушений — 0 находок."
        )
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
        print("Структура фронтенда соответствует ADR-0029: области, алиасы и направление импортов в порядке.")
        return 0
    report(findings, args.src)
    return 1


if __name__ == "__main__":
    sys.exit(main())
