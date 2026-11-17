"""T-014: документация не расходится с кодом."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
GLOSSARY = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")


def test_readme_structure_lists_backend() -> None:
    structure = README.split("## Структура", 1)[1].split("```", 2)[1]
    assert "backend/" in structure
    assert "app/" in structure
    assert "contract/" in structure
    assert "tests/" in structure


def test_readme_links_plan_range() -> None:
    assert "C-001…C-005" in README
    assert "C-001…C-004" not in README


def test_readme_status_mentions_five_flags_and_no_ml() -> None:
    status = README.split("## Статус", 1)[1]
    assert "Пять флагов" in status
    for flag in ("проскальзывание", "концентрация", "ГО", "затраты и события", "право на сделку"):
        assert flag in status, f"в статусе нет флага {flag}"
    assert "ML на этом шаге нет" in status


def test_glossary_has_execution_terms() -> None:
    for term in ("Walk-the-book", "Implementation shortfall (IS)", "Альтернативное исполнение"):
        assert f"**{term}**" in GLOSSARY, f"в глоссарии нет термина {term}"


def test_glossary_definition_matches_code_markup() -> None:
    assert "VWAP" in GLOSSARY.split("**Walk-the-book**", 1)[1].split("\n\n", 1)[0]
    assert "totalBps" in GLOSSARY.split("**Implementation shortfall (IS)**", 1)[1].split("\n\n", 1)[0]
    assert "верхняя граница" in GLOSSARY.split("**Альтернативное исполнение**", 1)[1].split("\n\n", 1)[0]
