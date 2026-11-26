"""Тесты FakeLLM — детерминированного двойника для тестов оркестратора.

Проверяется поведение, на которое опирается оркестратор: очередь ответов и ошибок,
фолбэк при исчерпании очереди, запись вызовов и сброс между кейсами.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.llm.client import LLMResponse, LLMTimeout
from fakes.llm import FakeLLM, FakeLLMResponse


def response(content: str | None = "Ответ", **fields: Any) -> FakeLLMResponse:
    return FakeLLMResponse(content=content, **fields)


async def test_returns_queued_responses_in_order_and_raises_configured_errors() -> None:
    """Очередь отдаётся по порядку, заданное исключение бросается вместо ответа."""
    fake = FakeLLM(responses=[response("первый"), LLMTimeout("нет ответа"), response("третий")])

    assert (await fake.complete([])).content == "первый"
    with pytest.raises(LLMTimeout):
        await fake.complete([])
    assert (await fake.complete([])).content == "третий"


async def test_empty_queue_without_fallback_returns_empty_answer() -> None:
    """Без фолбэка исчерпанная очередь даёт пустой ответ с finish_reason=stop."""
    fake = FakeLLM()

    answer = await fake.complete([])

    assert isinstance(answer, LLMResponse), "FakeLLM должен отдавать LLMResponse"
    assert answer.content is None
    assert answer.tool_calls == []
    assert answer.finish_reason == "stop"
    assert answer.usage["total_tokens"] == 0


async def test_fallback_is_used_when_queue_is_empty() -> None:
    """Фолбэк отдаётся с заданными tool_calls и finish_reason."""
    fake = FakeLLM(
        responses=[response("единственный")],
        fallback_content="шаблон",
        fallback_tool_calls=[
            {"id": "c1", "type": "function", "function": {"name": "f", "arguments": {}}}
        ],
        fallback_finish_reason="tool_calls",
    )

    await fake.complete([])
    answer = await fake.complete([])

    assert answer.content == "шаблон"
    assert answer.finish_reason == "tool_calls"
    assert answer.tool_calls[0]["function"]["name"] == "f"


async def test_records_each_call_with_messages_and_tools() -> None:
    """Каждый вызов пишется в журнал вместе с messages и tools."""
    fake = FakeLLM()
    messages = [{"role": "user", "content": "Hi"}]
    tools = [{"type": "function", "function": {"name": "f"}}]

    await fake.complete(messages, tools, options={"reasoning": {"enabled": False}})
    await fake.complete([{"role": "user", "content": "Ещё"}])

    calls = fake.recorded_calls()
    assert [call["call_count"] for call in calls] == [1, 2]
    assert calls[0]["messages"] == messages
    assert calls[0]["tools"] == tools
    assert calls[0]["options"] == {"reasoning": {"enabled": False}}
    assert calls[1]["tools"] is None
    assert calls[1]["options"] is None


async def test_reset_restores_queue_and_clears_log() -> None:
    """reset() возвращает очередь в исходное состояние и чистит журнал."""
    fake = FakeLLM(responses=[response("раз"), response("два")])

    await fake.complete([])
    fake.reset()

    assert fake.recorded_calls() == []
    assert (await fake.complete([])).content == "раз"
    assert (await fake.complete([])).content == "два"
