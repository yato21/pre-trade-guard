"""T-014: документация не расходится с кодом.

После разворота документации 24.11.2026 факты о продукте живут в docs/state.md и docs/brief.md,
протокол — в AGENTS.md, а README стал точкой входа и картой документов. Поэтому тест проверяет
README как карту (ссылки и верхнеуровневые каталоги), а факты о пяти флагах и отсутствии ML —
там, где они теперь лежат. Дублировать текст факта в README не требуется: правило «один факт —
одно место» (CONTRIBUTING.md).
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
GLOSSARY = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
STATE = (ROOT / "docs" / "state.md").read_text(encoding="utf-8")

# Карта документов, которую README обязан открывать читателю (порядок — из AGENTS.md).
README_LINKS = (
    "docs/brief.md",
    "docs/state.md",
    "docs/roadmap.md",
    "docs/board.md",
    "AGENTS.md",
    "CONTRIBUTING.md",
)

# Верхнеуровневые каталоги из блока «Структура».
TOP_LEVEL = ("backend/", "frontend/", "tools/collector/", "deploy/", ".grace/", "docs/")


def test_readme_maps_to_canonical_docs() -> None:
    for link in README_LINKS:
        assert link in README, f"README не ссылается на {link}"


def test_readme_structure_lists_top_level_dirs() -> None:
    structure = README.split("## Структура", 1)[1].split("```", 2)[1]
    for entry in TOP_LEVEL:
        assert entry in structure, f"в структуре нет {entry}"


def test_state_lists_five_flags() -> None:
    assert "Пять флагов" in STATE
    for flag in ("Проскальзывание", "концентрация", "ГО", "затраты и события", "право на сделку"):
        assert flag in STATE, f"в state.md нет флага {flag}"


def test_state_keeps_ml_out_of_mvp() -> None:
    row = next((line for line in STATE.splitlines() if line.startswith("| ML-слой")), None)
    assert row is not None, "в state.md нет строки про ML-слой"
    assert "отложен" in row, "ML-слой описан не как отложенный"


def test_glossary_has_execution_terms() -> None:
    for term in ("Walk-the-book", "Implementation shortfall (IS)", "Альтернативное исполнение"):
        assert f"**{term}**" in GLOSSARY, f"в глоссарии нет термина {term}"


def test_glossary_definition_matches_code_markup() -> None:
    assert "VWAP" in GLOSSARY.split("**Walk-the-book**", 1)[1].split("\n\n", 1)[0]
    assert "totalBps" in GLOSSARY.split("**Implementation shortfall (IS)**", 1)[1].split("\n\n", 1)[0]
    assert "верхняя граница" in GLOSSARY.split("**Альтернативное исполнение**", 1)[1].split("\n\n", 1)[0]
