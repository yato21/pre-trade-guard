"""Тесты FakeLLM — детерминированного клиента для оркестратора."""

from __future__ import annotations

from typing import Any

import pytest

from app.llm.client import (
    FakeLLM,
    FakeLLMResponse,
    LLMProtocolError,
    LLMResponse,
    LLMTimeout,
)


def make_response(
    content: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
) -> FakeLLMResponse:
    return FakeLLMResponse(
        content=content,
        tool_calls=tool_calls or [],
        finish_reason="stop",
        usage={"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
    )


def test_fake_llm_initialization_with_responses() -> None:
    """FakeLLM создаётся с очередью ответов."""
    responses = [
        make_response("Hello"),
        make_response(
            tool_calls=[
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "f", "arguments": {}},
                }
            ]
        ),
    ]

    fake = FakeLLM(responses=responses)

    assert len(fake._queue) == 2


def test_fake_llm_initialization_default() -> None:
    """FakeLLM создаётся с пустой очередью."""
    fake = FakeLLM()

    assert fake._queue == []
    assert fake.recorded_calls() == []


def test_fake_llm_fallback_content() -> None:
    """FakeLLM с фолбэк-контентом при пустой очереди."""
    fake = FakeLLM(fallback_content="Fallback text")

    assert fake._fallback_content == "Fallback text"


@pytest.mark.asyncio
async def test_fake_llm_complete_with_responses() -> None:
    """complete() отдаёт следующий ответ из очереди, затем фолбэк."""
    fake = FakeLLM(
        responses=[
            make_response("First answer"),
            make_response(
                tool_calls=[
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "f", "arguments": {}},
                    }
                ]
            ),
        ],
        fallback_content="Fallback text",
    )

    response1 = await fake.complete(messages=[{"role": "user", "content": "Hi"}])
    assert response1.content == "First answer"
    assert response1.tool_calls == []

    response2 = await fake.complete(messages=[{"role": "user", "content": "Hi"}])
    assert response2.content is None
    assert len(response2.tool_calls) == 1

    response3 = await fake.complete(messages=[{"role": "user", "content": "Hi"}])
    assert response3.content == "Fallback text"
    assert response3.tool_calls == []


@pytest.mark.asyncio
async def test_fake_llm_complete_records_call() -> None:
    """complete() записывает messages, tools и номер вызова."""
    fake = FakeLLM(responses=[make_response("ok")])
    messages = [{"role": "user", "content": "Hi"}]
    tools = [{"type": "function", "function": {"name": "f"}}]

    await fake.complete(messages=messages, tools=tools)

    calls = fake.recorded_calls()
    assert len(calls) == 1
    assert calls[0]["messages"] == messages
    assert calls[0]["tools"] == tools
    assert calls[0]["call_count"] == 1


@pytest.mark.asyncio
async def test_fake_llm_raises_configured_error() -> None:
    """Очередь может содержать исключение: оно бросается как есть."""
    fake = FakeLLM(
        responses=[
            make_response("before error"),
            LLMTimeout("timeout"),
            LLMProtocolError("bad protocol"),
        ]
    )

    assert (await fake.complete(messages=[])).content == "before error"

    with pytest.raises(LLMTimeout):
        await fake.complete(messages=[])

    with pytest.raises(LLMProtocolError):
        await fake.complete(messages=[])


@pytest.mark.asyncio
async def test_fake_llm_returns_llm_response() -> None:
    """FakeLLM реализует тот же протокол ответа, что и LLMClient."""
    fake = FakeLLM(responses=[make_response("ok")])

    response = await fake.complete(messages=[])

    assert isinstance(response, LLMResponse)
    assert response.usage["total_tokens"] == 30


def test_fake_llm_reset_restores_queue_and_clears_log() -> None:
    """reset() возвращает очередь в исходное состояние и очищает журнал."""
    fake = FakeLLM(responses=[make_response("Hi")], fallback_content="Fallback")

    import asyncio

    async def run() -> None:
        await fake.complete(messages=[{"role": "user", "content": "Hi"}])
        assert len(fake.recorded_calls()) == 1

        fake.reset()
        assert fake.recorded_calls() == []
        assert len(fake._queue) == 1

        response = await fake.complete(messages=[{"role": "user", "content": "Hi"}])
        assert response.content == "Hi"

    asyncio.run(run())


@pytest.mark.asyncio
async def test_fake_llm_fallback_when_queue_empty() -> None:
    """Когда очередь пуста — используется фолбэк."""
    fake = FakeLLM(
        fallback_content="Fallback content",
        fallback_tool_calls=[
            {
                "id": "c1",
                "type": "function",
                "function": {"name": "f", "arguments": {}},
            }
        ],
    )

    response = await fake.complete(messages=[{"role": "user", "content": "Hi"}])

    assert response.content == "Fallback content"
    assert response.tool_calls == [
        {
            "id": "c1",
            "type": "function",
            "function": {"name": "f", "arguments": {}},
        }
    ]


@pytest.mark.asyncio
async def test_fake_llm_no_fallback_when_queue_empty() -> None:
    """Когда очередь пуста и фолбэка нет — пустой ответ."""
    fake = FakeLLM()

    response = await fake.complete(messages=[{"role": "user", "content": "Hi"}])

    assert response.content is None
    assert response.tool_calls == []
