#!/usr/bin/env python3
"""Ворота структуры фронтенда: каталоги, публичный API, алиасы и направление импортов.

Правило — ADR-0029 (основание: docs/research/frontend-structure.md). Коротко: `components/ui` — кит
примитивов (файл и есть единица API, barrel не нужен), `components/<фича>` — фича с `index.ts` как
публичным API, общий код и общие данные — в `lib`, домен — в `domain`, зависимости идут только вниз, а
за пределы своей области выходят только через алиас `@/` — глубокие относительные импорты запрещены.

Почему ворота, а не договорённость: структура уже один раз держалась на честном слове, и этого хватило
для второго каталога примитивов и импорта в чужие внутренности. Второе: TypeScript не проверяет алиасы
на рантайме («appear to work in TypeScript but will crash at runtime»), поэтому конфигурацию из двух
мест надо стеречь отдельно.

Проверяемые правила:
  R1  в `components/` нет файлов на верхнем уровне — всё живёт в каталогах;
  R2  у каждой фичи есть `index.ts` или `index.tsx` (у `ui` его нет: файл-примитив и есть API);
  R3  снаружи фичи — только её `index.ts(x)`; `components/ui/<Файл>` импортируется напрямую;
  R4  `src/lib`, `src/domain`, `src/hooks`, `src/api` не зависят от `src/components`;
  R5  `components/ui` — лист: примитивы не зависят от фич;
  R6  имена каталогов в `components` — строчные через дефис;
  R7  путь без сокращений: относительный импорт не глубже одного уровня (`./x`, `../x` можно,
      `../../` — нет), а `..` внутри алиаса или корневого пути запрещён вовсе;
  R8  форматтеры живут только в `lib/format.ts`: в `components` нет ни файлов `format*`, ни
      каталогов `format/**`;
  R9  импорт разрешается в существующий файл: удалённый баррель `@/components/ui` — нарушение, а не
      ошибка, которую потом поймает `tsc`.

Устойчивость разбора (после независимой атаки на эти ворота, см. docs/evidence/C-028.md):
  * пути нормализуются лексически (`@/lib/../components/...` больше не обходит границы), поэтому
    `..` внутри алиаса не прячет чужую фичу, а симлинк не подменяет расположение файла;
  * глубина относительного импорта считается по числу ведущих `..`, а не по началу строки;
  * импорты ищутся как операторы в начале строки, поэтому текст в комментариях и строках-литералах
    больше не считается импортом, а перенос строки внутри оператора — не прячет его;
  * существование проверяется для любого файла (ассеты, `?raw`, `?inline`, `.scss` — законны), а
    корневой импорт `/src/...` разрешается от каталога фронтенда, а не игнорируется.

Запуск:
  python3 scripts/check_frontend_structure.py              # проверить frontend/src репозитория
  python3 scripts/check_frontend_structure.py --self-test  # проверить сами ворота на деревьях-ловушках
"""

import argparse
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC = ROOT / "frontend" / "src"
COMPONENT_DIR = "components"
UI = "ui"
ALIAS = "@/"
LAYERS = ("lib", "domain", "hooks", "api")
FEATURE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
FORMAT_NAME = re.compile(r"^format", re.IGNORECASE)
SOURCE_SUFFIXES = (".ts", ".tsx")
SKIP_PARTS = ("node_modules", "dist")
# Оператор импорта/реэкспорта в начале строки. Что важно в шаблоне:
#   * `^[ \t]*` — оператор стоит в начале строки, поэтому текст в комментарии или строке не считается
#     импортом (закомментированный `// import ...` больше не находка);
#   * `[^;=]*?` — часть между ключевым словом и `from` живёт внутри одного оператора (до `;`) и не
#     содержит `=`, иначе выражение вида `export const s = '... from "..."'` читалось бы как импорт;
#   * `\s*` после `from` — перенос строки внутри оператора не прячет импорт.
FROM_STATEMENT = re.compile(r"""(?m)^[ \t]*(?:import|export)\b[^;=]*?\bfrom\s*["']([^"']+)["']""")
# Побочный импорт и динамический импорт в начале строки: `import "./ui.css"`, `import("@/x")`.
BARE_STATEMENT = re.compile(r"""(?m)^[ \t]*import\s*\(?\s*["']([^"']+)["']""")

RULES = {
    "R1": "файл на верхнем уровне components",
    "R2": "у фичи нет index.ts(x)",
    "R3": "импорт вглубь чужой фичи",
    "R4": "зависимость слоя вверх, к components",
    "R5": "примитивы зависят от фичи",
    "R6": "имя каталога не строчное через дефис",
    "R7": "путь с `..`: относительный не глубже уровня, алиас — без сокращений",
    "R8": "форматтер внутри components, а не в lib/format.ts",
    "R9": "импорт не разрешается в существующий файл",
}


@dataclass(frozen=True)
class Finding:
    rule: str
    path: Path
    line: int
    detail: str


def normalize(path: Path) -> Path:
    """Лексическая нормализация: `..` схлопывается без обращения к файловой системе и к симлинкам."""
    return Path(os.path.normpath(str(path)))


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


def iter_imports(text: str):
    """Импорты и реэкспорты с номером строки. Разбор по операторам, а не по строкам."""
    seen: set[tuple[int, str]] = set()
    for pattern in (FROM_STATEMENT, BARE_STATEMENT):
        for match in pattern.finditer(text):
            line = text[: match.start()].count("\n") + 1
            item = (line, match.group(1))
            if item not in seen:
                seen.add(item)
                yield item


def resolve(source: Path, specifier: str, src: Path) -> Path | None:
    """Путь импорта без учёта запроса (`?raw`); `None` — внешний пакет."""
    path = specifier.split("?", 1)[0]
    if path.startswith("/"):
        # Корневой импорт Vite считает от каталога проекта: /src/... — это <frontend>/src/...
        return normalize(src.parent / path.lstrip("/"))
    if path.startswith(ALIAS):
        return normalize(src / path[len(ALIAS) :])
    if path.startswith("."):
        return normalize(source.parent / path)
    return None


def resolves_to_file(target: Path) -> bool:
    """Импорт должен указывать на файл или на каталог с index.ts(x), иначе сборка упадёт."""
    if target.is_file():
        return True
    if target.is_dir():
        return any((target / f"index{suffix}").is_file() for suffix in SOURCE_SUFFIXES)
    return any(target.with_suffix(suffix).is_file() for suffix in SOURCE_SUFFIXES)


def up_levels(source_dir: Path, target: Path) -> int:
    """Сколько уровней вверх уходит относительный путь (0 — внутрь или рядом)."""
    parts = Path(os.path.relpath(str(target), str(source_dir))).parts
    depth = 0
    for part in parts:
        if part == "..":
            depth += 1
        else:
            break
    return depth


def check_layout(src: Path) -> list[Finding]:
    findings: list[Finding] = []
    components = src / COMPONENT_DIR
    if not components.is_dir():
        return [Finding("R1", components, 1, "каталога components нет")]
    for child in sorted(components.iterdir()):
        if child.is_file():
            findings.append(Finding("R1", child, 1, "компонент лежит вне каталога фичи"))
            continue
        if not FEATURE_NAME.match(child.name):
            findings.append(Finding("R6", child, 1, f"имя {child.name!r} не строчное-через-дефис"))
        if child.name != UI and not any(
            (child / f"index{suffix}").is_file() for suffix in SOURCE_SUFFIXES
        ):
            findings.append(Finding("R2", child, 1, "нет index.ts(x): фича без публичного API"))
    for path in sources(src):
        relative = path.resolve().relative_to(components.resolve()) if _under(path, components) else None
        if relative is None:
            continue
        # Форматтер — это и файл `format*.ts(x)`, и любой файл внутри каталога `format/**`.
        segments = relative.parts
        if any(FORMAT_NAME.match(segment) for segment in segments):
            findings.append(
                Finding("R8", path, 1, "форматтеры живут в lib/format.ts (ADR-0029)")
            )
    return findings


def _under(path: Path, directory: Path) -> bool:
    try:
        path.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


def check_imports(src: Path) -> list[Finding]:
    findings: list[Finding] = []
    components = src / COMPONENT_DIR
    layers = tuple(src / name for name in LAYERS)
    for path in sources(src):
        # Расположение файла — по его настоящему пути: симлинк внутри фичи не подменяет область.
        real = path.resolve()
        source_owner = owner(real, components.resolve())
        in_layer = any(_under(real, layer) for layer in layers)
        text = path.read_text(encoding="utf-8")
        for line, specifier in iter_imports(text):
            target = resolve(real, specifier, src)
            if target is None:
                continue
            written = specifier.split("?", 1)[0]
            walks_up = written.count("../") > 1 or (
                written.startswith(".") and up_levels(real.parent, target) > 1
            )
            # `..` внутри алиаса или корневого пути не бывает законным: это всегда попытка
            # спрятать настоящий адрес (`@/lib/../components/...`), и разбирать такие пути нельзя.
            dots_in_absolute = not written.startswith(".") and ".." in Path(written).parts
            if walks_up or dots_in_absolute:
                findings.append(
                    Finding("R7", path, line, f"{specifier}: путь с `..` — только @/ без сокращений")
                )
            if not resolves_to_file(target):
                findings.append(
                    Finding("R9", path, line, f"{specifier}: такого файла или index.ts(x) нет")
                )
                continue
            target_owner = owner(target, components)
            if target_owner is None:
                continue
            if in_layer:
                findings.append(Finding("R4", path, line, f"{specifier}: слой зависит от components"))
                continue
            if target_owner == source_owner:
                continue
            if target_owner == UI:
                continue  # кит: файл-примитив и есть единица API
            if source_owner == UI:
                findings.append(
                    Finding("R5", path, line, f"{specifier}: примитив зависит от фичи {target_owner}")
                )
                continue
            barrel = target == components / target_owner or target in {
                components / target_owner / "index",
                components / target_owner / "index.ts",
                components / target_owner / "index.tsx",
            }
            if not barrel:
                findings.append(
                    Finding("R3", path, line, f"{specifier}: только через {target_owner}/index.ts")
                )
    return findings


def check(src: Path) -> list[Finding]:
    src = src.resolve()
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


# Дерево-ловушка: каждый файл нарушает ровно одно правило. Отдельно проверяются обходы, которые
# нашла независимая атака на ворота: `..` внутри алиаса, `./../../`, перенос строки, каталог format/**.
SELF_TEST_TRAPS = {
    # R1, R6, R2
    "components/loose.tsx": "export const loose = 1;\n",
    "components/BadName/index.ts": "export const bad = 1;\n",
    "components/overlay/Sheet.tsx": "export default function Sheet() { return null; }\n",
    # R3: прямой обход публичного API и три обхода через `..`
    "components/hint/index.ts": "export const hint = 1;\n",
    "components/order/index.ts": 'export { default } from "./OrderScreen";\n',
    "components/order/OrderScreen.tsx": (
        'import { formatLots } from "../hint/format";\n'
        "export default function OrderScreen() { return formatLots(1); }\n"
    ),
    "App.tsx": 'import OrderScreen from "@/components/order/OrderScreen";\nexport default OrderScreen;\n',
    "deep-a.tsx": 'import OrderScreen from "@/lib/../components/order/OrderScreen";\nexport default OrderScreen;\n',
    "components/hint/deep-k.tsx": (
        'import OrderScreen from "@/components/ui/../order/OrderScreen";\nexport const k = OrderScreen;\n'
    ),
    # R3 через перенос строки внутри оператора
    "components/hint/wrapped.tsx": (
        "import { HintCard } from\n"
        '  "@/components/hint/HintCard";\n'
        "export const wrapped = HintCard;\n"
    ),
    # R9: несуществующий путь, в том числе с переносом строки
    "components/order/missing.ts": 'import { x } from "@/components/hint/DoesNotExist";\nexport const m = x;\n',
    "components/order/missing-wrapped.ts": (
        "import { x } from\n"
        '  "@/components/hint/DoesNotExist";\n'
        "export const mw = x;\n"
    ),
    # R4: слой тянет components напрямую и через `..` в алиасе
    "lib/up.ts": 'import { hint } from "../components/hint";\nexport const up = hint;\n',
    "lib/up-alias.ts": 'import { hint } from "@/lib/../components/hint";\nexport const up = hint;\n',
    # R5: примитив зависит от фичи напрямую и через `..`
    "components/ui/Badge.tsx": "export default function Badge() { return null; }\n",
    "components/ui/from-feature.ts": 'import { hint } from "../hint";\nexport const f = hint;\n',
    # R7: `../../` и `./../../`
    "components/order/deep-relative.ts": 'import { formatLots } from "../../lib/format";\nexport const d = formatLots;\n',
    "components/order/tricky-relative.ts": 'import { formatLots } from "./../../lib/format";\nexport const t = formatLots;\n',
    "components/order/alias-dots.ts": (
        'import O from "@/components/hint/../../components/order/OrderScreen";\nexport const a = O;\n'
    ),
    "lib/deep-relative.ts": 'import { x } from "../../domain/x";\nexport const l = x;\n',
    # R8: файл-форматтер, каталог форматтеров и другое написание
    "components/order/format.ts": "export const format = (n: number) => `${n}`;\n",
    "components/order/format/lots.ts": "export const lots = (n: number) => `${n}`;\n",
    "components/order/FormatLots.ts": "export const lots = (n: number) => `${n}`;\n",
}

# Дерево без нарушений: проверяем, что ворота молчат. Здесь кит `ui` без `index.ts`, алиасы,
# относительный импорт внутри своей фичи, комментарий с текстом импорта и импорт ассета.
SELF_TEST_CLEAN = {
    "components/ui/Badge.tsx": "export default function Badge() { return null; }\n",
    "components/ui/Sheet.tsx": 'import { useThing } from "@/hooks/useThing";\nexport const Sheet = useThing;\n',
    "components/hint/index.ts": "export const hint = 1;\n",
    "components/hint/HintCard.tsx": (
        "// import { Old } from \"@/components/hint/RemovedAgesAgo\";\n"
        "export const HintCard = 1;\n"
    ),
    "components/order/index.ts": 'export { default } from "./OrderScreen";\n',
    "components/order/OrderScreen.tsx": (
        'import { formatLots } from "@/lib/format";\n'
        'import Badge from "@/components/ui/Badge";\n'
        'import Icon from "@/assets/logo.svg";\n'
        "import CtaBar from \"./CtaBar\";\n"
        "export default function OrderScreen() { return [formatLots(1), Badge, Icon, CtaBar]; }\n"
    ),
    "components/order/CtaBar.tsx": "export default function CtaBar() { return null; }\n",
    "components/order/fields/PriceField.tsx": "export const PriceField = () => null;\n",
    "assets/logo.svg": "<svg />\n",
    "lib/format.ts": "export const formatLots = (n: number) => `${n}`;\n",
    "hooks/useThing.ts": 'import { formatLots } from "@/lib/format";\nexport const useThing = () => formatLots(1);\n',
    "App.tsx": 'import OrderScreen from "@/components/order";\nexport default OrderScreen;\n',
    # Публичный API можно назвать и с расширением: `allowImportingTsExtensions` включён.
    "public-api.ts": 'import OrderScreen from "@/components/order/index.ts";\nexport default OrderScreen;\n',
}


def self_test() -> int:
    """Проверяет, что каждое правило срабатывает и что дерево без нарушений молчит."""
    expected = set(RULES)
    with tempfile.TemporaryDirectory(prefix="fe-structure-") as tmp:
        caught = {finding.rule for finding in check(_build(Path(tmp) / "traps", SELF_TEST_TRAPS))}

        clean_findings = check(_build(Path(tmp) / "clean", SELF_TEST_CLEAN))
        if clean_findings:
            report(clean_findings, Path(tmp) / "clean")
            print("Ворота ложно срабатывают на дереве без нарушений.")
            return 1

        for rule in sorted(caught):
            print(f"  ловушка поймана: [{rule}] {RULES[rule]}")
        missing = expected - caught
        extra = caught - expected
        if missing or extra:
            print(f"Ворота не работают: не поймано {sorted(missing)}, лишнее {sorted(extra)}")
            return 1
        print(
            f"Самопроверка: все {len(expected)} правил ловят своё нарушение, "
            "дерево без нарушений — 0 находок."
        )
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC, help="каталог frontend/src")
    parser.add_argument("--self-test", action="store_true", help="проверить сами ворота на ловушках")
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    # Каталог приводим к абсолютному: иначе относительный `--src` ломает сравнение с components.
    src = args.src.resolve()
    findings = check(src)
    if not findings:
        print("Структура фронтенда соответствует ADR-0029: области, алиасы и направление импортов в порядке.")
        return 0
    report(findings, src)
    return 1


if __name__ == "__main__":
    sys.exit(main())
