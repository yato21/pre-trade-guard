"""Двойник модели для тестов оркестратора и адаптера.

Лежит вне продакшн-модулей: тестовый двойник не должен попадать в граф зависимостей приложения.
Повторяет протокол адаптера, включая поток: оркестратор всегда просит поток ради времени до первого
токена, поэтому двойник обязан принимать `stream` и уметь вернуть `ttft_ms`.
"""

from __future__ import annotations

from typing import Any

from app.llm.client import LLMResponse


class FakeLLMResponse(LLMResponse):
    """Ответ двойника: детерминирован и позволяет задать время до первого токена."""

    def __init__(
        self,
        content: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        finish_reason: str | None = "stop",
        usage: dict[str, Any] | None = None,
        ttft_ms: float | None = 0.0,
    ) -> None:
        super().__init__(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage
            or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            ttft_ms=ttft_ms,
        )


class FakeLLM:
    """Очередь заранее заданных ответов и ошибок с записью вызовов."""

    def __init__(
        self,
        responses: list[LLMResponse | Exception] | None = None,
        *,
        fallback_content: str | None = None,
        fallback_tool_calls: list[dict[str, Any]] | None = None,
        fallback_finish_reason: str = "stop",
    ) -> None:
        self._initial_queue: list[LLMResponse | Exception] = list(responses or [])
        self._queue: list[LLMResponse | Exception] = list(self._initial_queue)
        self._fallback_content = fallback_content
        self._fallback_tool_calls = fallback_tool_calls
        self._fallback_finish_reason = fallback_finish_reason
        self._call_log: list[dict[str, Any]] = []

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        options: dict[str, Any] | None = None,
        stream: bool = False,
    ) -> LLMResponse:
        """Вернуть следующий ответ из очереди, бросить заданную ошибку или фолбэк."""
        self._call_log.append(
            {
                "messages": messages,
                "tools": tools,
                "options": dict(options) if options else None,
                "stream": stream,
                "call_count": len(self._call_log) + 1,
            }
        )

        if self._queue:
            item = self._queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        if self._fallback_content is not None:
            return FakeLLMResponse(
                content=self._fallback_content,
                tool_calls=self._fallback_tool_calls,
                finish_reason=self._fallback_finish_reason,
            )

        return FakeLLMResponse()

    def recorded_calls(self) -> list[dict[str, Any]]:
        """Записанные вызовы для проверок в тестах."""
        return list(self._call_log)

    def reset(self) -> None:
        """Вернуть очередь в исходное состояние и очистить журнал вызовов."""
        self._queue = list(self._initial_queue)
        self._call_log.clear()
