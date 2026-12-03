"""Замерщик текста: счётчик предложений не режет сокращения и десятичные дроби (C-045)."""

from __future__ import annotations

from app.tools.prompt_bench import split_sentences, text_metrics


def test_abbreviation_does_not_end_a_sentence() -> None:
    """Точка в «б.п.» перед строчной буквой фразу не заканчивает."""
    text = "Спред 3,33 б.п. при середине 300,1 — шире обычного. Заявка исполняется целиком."

    assert len(split_sentences(text)) == 2


def test_three_sentences_are_counted() -> None:
    """Три человеческие фразы дают три предложения, а не пять."""
    text = "Первая фраза. Вторая фраза. Третья фраза."

    assert len(split_sentences(text)) == 3
    assert text_metrics(text)["sentences"] == 3


def test_decimal_points_do_not_split_sentences() -> None:
    """Точки в дробях и в разрядах не считаются концом предложения."""
    text = "Цена 300.15 выросла до 300.20. Издержки 1.82 б.п."

    assert len(split_sentences(text)) == 2
