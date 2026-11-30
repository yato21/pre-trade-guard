"""Тесты LLMClient — асинхронного адаптера OpenAI-совместимого API."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.llm.client import (
    LLMConfigError,
    LLMError,
    LLMAuthenticationError,
    LLMClient,
    LLMProtocolError,
    LLMRateLimited,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
    LLMValidationError,
    create_llm_client,
)


def make_client(
    handler: Any,
    *,
    base_url: str = "http://llm.test",
    model: str = "test-model",
    timeout_seconds: float = 5.0,
    api_key: str | None = None,
) -> LLMClient:
    """Создать клиент с httpx.MockTransport: сеть не используется."""
    client = LLMClient(
        base_url=base_url,
        model=model,
        timeout_seconds=timeout_seconds,
        api_key=api_key,
    )
    client._httpx_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        timeout=timeout_seconds,
        headers=client._default_headers(),
    )
    return client


def json_response(payload: dict[str, Any], status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=payload)


def ok_payload(
    content: str | None = "Ответ модели",
    tool_calls: list[dict[str, Any]] | None = None,
    finish_reason: str | None = "stop",
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "choices": [{"message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
    }


@pytest.mark.asyncio
async def test_complete_sends_expected_request_and_parses_content() -> None:
    """POST уходит на /chat/completions с model и messages; ответ разбирается."""
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["json"] = json.loads(request.content)
        return json_response(ok_payload())

    client = make_client(handler)
    response = await client.complete(
        messages=[{"role": "user", "content": "Hi"}],
    )

    assert captured["url"] == "http://llm.test/chat/completions"
    assert captured["json"]["model"] == "test-model"
    assert captured["json"]["messages"] == [{"role": "user", "content": "Hi"}]
    assert captured["json"]["stream"] is False
    assert "tools" not in captured["json"]
    assert "authorization" not in captured["headers"]
    assert response.content == "Ответ модели"
    assert response.tool_calls == []
    assert response.finish_reason == "stop"
    assert response.usage["total_tokens"] == 30


@pytest.mark.asyncio
async def test_tools_are_sent_only_when_non_empty() -> None:
    """Пустой список tools не добавляется в запрос, непустой — добавляется."""
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = json.loads(request.content)
        return json_response(ok_payload())

    client = make_client(handler)
    await client.complete(messages=[{"role": "user", "content": "Hi"}], tools=[])
    assert "tools" not in captured["json"]

    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Get weather",
                "parameters": {"type": "object"},
            },
        }
    ]
    await client.complete(messages=[{"role": "user", "content": "Hi"}], tools=tools)
    assert captured["json"]["tools"] == tools


@pytest.mark.asyncio
async def test_content_null_with_single_tool_call() -> None:
    """content=null и один tool_call с arguments-объектом разбираются."""
    client = make_client(
        lambda request: json_response(
            ok_payload(
                content=None,
                finish_reason="tool_calls",
                tool_calls=[
                    {
                        "id": "call_123",
                        "type": "function",
                        "function": {
                            "name": "get_weather",
                            "arguments": {"city": "Moscow"},
                        },
                    }
                ],
            )
        )
    )

    response = await client.complete(messages=[{"role": "user", "content": "Hi"}])

    assert response.content is None
    assert response.finish_reason == "tool_calls"
    assert response.tool_calls == [
        {
            "id": "call_123",
            "type": "function",
            "function": {"name": "get_weather", "arguments": {"city": "Moscow"}},
        }
    ]


@pytest.mark.asyncio
async def test_multiple_tool_calls_and_json_string_arguments() -> None:
    """Несколько tool_calls и arguments строкой-JSON разбираются в объекты."""
    client = make_client(
        lambda request: json_response(
            ok_payload(
                content=None,
                finish_reason="tool_calls",
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "func1", "arguments": "{}"},
                    },
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {
                            "name": "func2",
                            "arguments": '{"key": "value"}',
                        },
                    },
                ],
            )
        )
    )

    response = await client.complete(messages=[{"role": "user", "content": "Hi"}])

    assert [call["function"]["name"] for call in response.tool_calls] == [
        "func1",
        "func2",
    ]
    assert response.tool_calls[0]["function"]["arguments"] == {}
    assert response.tool_calls[1]["function"]["arguments"] == {"key": "value"}


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", ["{not json", "[1, 2]"])
async def test_invalid_tool_call_arguments_raise_protocol_error(arguments: str) -> None:
    """Битый JSON и JSON-массив в arguments — LLMProtocolError, а не тихая подмена."""
    client = make_client(
        lambda request: json_response(
            ok_payload(
                content=None,
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "func1", "arguments": arguments},
                    }
                ],
            )
        )
    )

    with pytest.raises(LLMProtocolError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_timeout_raises_llm_timeout() -> None:
    """Таймаут транспорта — LLMTimeout."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = make_client(handler, timeout_seconds=0.01)

    with pytest.raises(LLMTimeout):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_connection_error_raises_unavailable() -> None:
    """Сетевая ошибка — LLMUnavailable."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = make_client(handler)

    with pytest.raises(LLMUnavailable):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_401_raises_authentication_error() -> None:
    """401 — LLMAuthenticationError."""
    client = make_client(
        lambda request: json_response({"detail": "Unauthorized"}, status=401)
    )

    with pytest.raises(LLMAuthenticationError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "secret", "body", "expected"),
    [
        (400, "sk-secret-value", "bad request for sk-secret-value", LLMValidationError),
        (500, "sk-abcdefghijklmnop", "x" * 290 + "sk-abcdefghijklmnop", LLMUnavailable),
    ],
)
async def test_error_details_do_not_leak_api_key(
    status: int, secret: str, body: str, expected: type[LLMError]
) -> None:
    """Текст ошибки не содержит ключ: ни целиком (400), ни на границе обрезки (500)."""
    client = make_client(lambda request: httpx.Response(status, text=body), api_key=secret)

    with pytest.raises(expected) as error:
        await client.complete(messages=[{"role": "user", "content": "Hi"}])

    assert secret not in str(error.value)
    assert "sk-abcdefg" not in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_429_raises_rate_limited(stream: bool) -> None:
    """429 — отдельный тип LLMRateLimited на обоих путях.

    На потоке тело ошибки читается до разбора: иначе 429 подменяется ошибкой чтения.
    """
    client = make_client(
        lambda request: httpx.Response(429, json={"error": {"message": "много запросов"}})
    )

    with pytest.raises(LLMRateLimited) as error:
        await client.complete(messages=[{"role": "user", "content": "Hi"}], stream=stream)

    assert "Rate Limit" in str(error.value)


@pytest.mark.asyncio
async def test_5xx_raises_unavailable() -> None:
    """5xx — LLMUnavailable."""
    client = make_client(
        lambda request: httpx.Response(503, text="Service Unavailable")
    )

    with pytest.raises(LLMUnavailable):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_message_not_object_raises_protocol_error() -> None:
    """message не объект — LLMProtocolError."""
    client = make_client(
        lambda request: json_response(
            {"choices": [{"message": "oops", "finish_reason": "stop"}]}
        )
    )

    with pytest.raises(LLMProtocolError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_api_key_is_sent_in_authorization_header() -> None:
    """Непустой ключ уходит в Authorization, пустой — нет."""
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers.get("authorization")
        return json_response(ok_payload())

    client = make_client(handler, api_key="sk-test")
    await client.complete(messages=[{"role": "user", "content": "Hi"}])
    assert captured["authorization"] == "Bearer sk-test"

    client = make_client(handler, api_key="")
    await client.complete(messages=[{"role": "user", "content": "Hi"}])
    assert captured["authorization"] is None


def test_repr_does_not_leak_api_key() -> None:
    """repr клиента не содержит ключ."""
    client = LLMClient(
        base_url="http://llm.test",
        model="test-model",
        api_key="sk-secret-value",
    )

    assert "sk-secret-value" not in repr(client)


def test_client_requires_base_url_and_model() -> None:
    """Пустые base_url или model — LLMConfigError."""
    with pytest.raises(LLMConfigError):
        LLMClient(base_url="", model="test-model")
    with pytest.raises(LLMConfigError):
        LLMClient(base_url="http://llm.test", model="")


def test_create_llm_client_requires_url_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Без адреса или модели клиент не создаётся: ни из окружения, ни из явных параметров."""
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)

    assert create_llm_client() is None, "пустое окружение"
    assert create_llm_client(base_url="", model="test") is None, "пустой адрес"
    assert create_llm_client(base_url="http://llm.test", model="") is None, "пустая модель"


def test_create_llm_client_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Конфигурация читается из окружения; пустой ключ допустим, опечатка в таймауте — дефолт."""
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.test/")
    monkeypatch.setenv("LLM_MODEL", "env-model")
    monkeypatch.setenv("LLM_TIMEOUT", "7.5")
    monkeypatch.setenv("LLM_API_KEY", "")

    client = create_llm_client()

    assert client is not None
    assert client.base_url == "http://llm.test"
    assert client.model == "env-model"
    assert client.timeout_seconds == 7.5
    assert client.api_key == ""

    explicit = create_llm_client(base_url="http://llm.test", model="test", api_key="")
    assert explicit is not None and explicit.api_key == "", "локальный провайдер без авторизации"

    monkeypatch.setenv("LLM_TIMEOUT", "not-a-number")
    fallback = create_llm_client()
    assert fallback is not None and fallback.timeout_seconds == 5.0, "опечатка не роняет клиент"


@pytest.mark.asyncio
async def test_close_releases_http_client() -> None:
    """close() закрывает httpx-клиент и сбрасывает ссылку."""
    client = make_client(lambda request: json_response(ok_payload()))

    await client.complete(messages=[{"role": "user", "content": "Hi"}])
    await client.close()

    assert client._httpx_client is None


def test_llm_response_defaults() -> None:
    """LLMResponse приводит None к пустым списку и словарю."""
    response = LLMResponse(
        content=None,
        tool_calls=None,
        finish_reason=None,
        usage=None,
    )

    assert response.tool_calls == []
    assert response.usage == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_usage",
    [
        {"total_tokens": "30"},
        {"total_tokens": -1},
        {"total_tokens": True},
        {"prompt_tokens": "10", "completion_tokens": 20},
    ],
)
async def test_invalid_usage_is_rejected(bad_usage: dict[str, Any]) -> None:
    """usage принимает только неотрицательные целые: строка, отрицательное, bool — ошибка протокола."""
    payload = ok_payload()
    payload["usage"] = bad_usage
    client = make_client(lambda request, body=payload: json_response(body))

    with pytest.raises(LLMProtocolError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_tool_call_requires_id_and_type() -> None:
    """Без id и type tool_call нельзя вернуть провайдеру эхом — это ошибка протокола."""
    for bad_call in (
        {"type": "function", "function": {"name": "f", "arguments": "{}"}},
        {"id": "call_1", "function": {"name": "f", "arguments": "{}"}},
        {"id": "", "type": "function", "function": {"name": "f", "arguments": "{}"}},
    ):
        client = make_client(lambda request, call=bad_call: json_response(ok_payload(tool_calls=[call])))

        with pytest.raises(LLMProtocolError):
            await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_failure_is_logged_without_api_key() -> None:
    """Отказ логируется типом и статусом; ключ в событие не попадает."""
    import structlog

    client = make_client(
        lambda request: json_response({"error": "boom"}, status=429),
        api_key="sk-secret-value",
    )

    with structlog.testing.capture_logs() as captured:
        with pytest.raises(LLMRateLimited):
            await client.complete(messages=[{"role": "user", "content": "Hi"}])

    assert captured, "отказ должен попадать в лог"
    assert captured[0]["kind"] == "rate_limited"
    assert captured[0]["status"] == 429
    assert "sk-secret-value" not in json.dumps(captured, ensure_ascii=False, default=str)


@pytest.mark.asyncio
async def test_usage_with_nested_details_is_accepted() -> None:
    """Реальный ответ OpenAI кладёт в usage вложенные объекты — это не скалярные счётчики."""
    payload = ok_payload()
    payload["usage"] = {
        "prompt_tokens": 10,
        "completion_tokens": 20,
        "total_tokens": 30,
        "prompt_tokens_details": {"cached_tokens": 0, "audio_tokens": 0},
        "completion_tokens_details": {"reasoning_tokens": 5},
    }
    client = make_client(lambda request: json_response(payload))

    response = await client.complete(messages=[{"role": "user", "content": "Hi"}])

    assert response.usage["prompt_tokens_details"] == {"cached_tokens": 0, "audio_tokens": 0}


@pytest.mark.asyncio
async def test_protocol_error_is_logged() -> None:
    """Битый протокол ответа тоже попадает в лог, а не только транспортные отказы."""
    import structlog

    client = make_client(lambda request: json_response({"choices": []}))

    with structlog.testing.capture_logs() as captured:
        with pytest.raises(LLMProtocolError):
            await client.complete(messages=[{"role": "user", "content": "Hi"}])

    assert captured, "протокольный отказ должен логироваться"
    assert captured[0]["kind"] == "protocol"


@pytest.mark.asyncio
async def test_non_json_and_non_object_bodies_are_protocol_errors() -> None:
    """Не-JSON тело и JSON-массив не являются ответом chat/completions."""
    for handler in (
        lambda request: httpx.Response(200, text="не json"),
        lambda request: httpx.Response(200, json=[1, 2, 3]),
    ):
        client = make_client(handler)

        with pytest.raises(LLMProtocolError):
            await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"choices": []},
        {},
        {"choices": ["строка"]},
        {"choices": [{}]},
        {"choices": [{"message": {"content": 42}}]},
        {"choices": [{"message": {"content": None, "tool_calls": "x"}}]},
        {"choices": [{"message": {"content": None, "tool_calls": [1]}}]},
        {"choices": [{"message": {"content": None, "tool_calls": [{"id": "c", "type": "function"}]}}]},
        {"choices": [{"message": {"content": None, "tool_calls": [{"id": "c", "type": "function", "function": {}}]}}]},
        {
            "choices": [
                {
                    "message": {
                        "content": None,
                        "tool_calls": [
                            {"id": "c", "type": "function", "function": {"name": "f", "arguments": 5}}
                        ],
                    }
                }
            ]
        },
        {"choices": [{"message": {"content": "ok"}}], "usage": "x"},
    ],
)
async def test_malformed_responses_are_protocol_errors(payload: dict[str, Any]) -> None:
    """Каждая ветка валидации ответа отдаёт LLMProtocolError, а не падение."""
    client = make_client(lambda request: json_response(payload))

    with pytest.raises(LLMProtocolError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_options_are_merged_into_request_payload() -> None:
    """options доходят до провайдера: reasoning выключен, длина ответа ограничена."""
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return json_response(ok_payload())

    client = make_client(handler)
    await client.complete(
        [{"role": "user", "content": "Hi"}],
        options={"reasoning": {"enabled": False}, "max_tokens": 200, "temperature": 0},
    )

    assert captured["reasoning"] == {"enabled": False}
    assert captured["max_tokens"] == 200
    assert captured["temperature"] == 0
    assert captured["model"] == "test-model"
    assert captured["messages"] == [{"role": "user", "content": "Hi"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["model", "messages", "stream", "tools"])
async def test_reserved_options_are_rejected(key: str) -> None:
    """Через options нельзя подменить модель, историю, режим потока или инструменты."""
    sent: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(1)
        return json_response(ok_payload())

    client = make_client(handler)

    with pytest.raises(ValueError) as error:
        await client.complete([{"role": "user", "content": "Hi"}], options={key: "x"})

    assert not isinstance(error.value, LLMError), "ошибка вызова — не отказ провайдера"
    assert sent == [], "запрос не должен уходить при неверных options"


# ── Поток: время до первого токена и сборка ответа из дельт ────────────────────


def sse(*chunks: str) -> httpx.Response:
    """Ответ-поток: каждая строка — отдельный фрагмент SSE."""
    body = "".join(f"data: {chunk}\n\n" for chunk in chunks)
    return httpx.Response(200, content=body.encode("utf-8"), headers={"content-type": "text/event-stream"})


def delta(**fields: Any) -> str:
    return json.dumps({"choices": [{"delta": fields}]}, ensure_ascii=False)


@pytest.mark.asyncio
async def test_stream_collects_text_and_measures_first_token() -> None:
    """Поток собирается в текст, а время до первого токена измеряется на первой непустой дельте."""
    handler = lambda request: sse(  # noqa: E731
        delta(role="assistant", content=""),
        delta(content="Сбербанк "),
        delta(content="на 300 "),
        delta(content="рублей"),
        json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
        "[DONE]",
    )
    client = make_client(handler)

    response = await client.complete([{"role": "user", "content": "Hi"}], stream=True)

    assert response.content == "Сбербанк на 300 рублей"
    assert response.finish_reason == "stop"
    assert response.ttft_ms is not None and response.ttft_ms >= 0
    assert response.tool_calls == []


@pytest.mark.asyncio
async def test_stream_assembles_tool_call_from_fragments() -> None:
    """Аргументы инструмента приходят фрагментами строки и склеиваются в один вызов."""
    handler = lambda request: sse(  # noqa: E731
        json.dumps({"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call_1", "type": "function",
             "function": {"name": "get_orderbook", "arguments": "{\"tick"}}]}}]}),
        json.dumps({"choices": [{"delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": "er\": \"SBER\"}"}}]}}]}),
        json.dumps({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}),
        "[DONE]",
    )
    client = make_client(handler)

    response = await client.complete([{"role": "user", "content": "Hi"}], stream=True)

    assert response.finish_reason == "tool_calls"
    assert response.tool_calls == [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "get_orderbook", "arguments": {"ticker": "SBER"}},
        }
    ]
    assert response.ttft_ms is None, "текста не было — времени до первого токена нет"


@pytest.mark.asyncio
async def test_stream_rejects_broken_chunk() -> None:
    """Битый фрагмент потока — ошибка протокола, а не частичный ответ."""
    client = make_client(lambda request: sse(delta(content="начало"), "{не json"))

    with pytest.raises(LLMProtocolError):
        await client.complete([{"role": "user", "content": "Hi"}], stream=True)


@pytest.mark.asyncio
async def test_stream_without_finish_is_protocol_error() -> None:
    """Поток, оборвавшийся без признака завершения, не считается успешным ответом."""
    client = make_client(lambda request: sse(delta(content="начало")))

    with pytest.raises(LLMProtocolError):
        await client.complete([{"role": "user", "content": "Hi"}], stream=True)


@pytest.mark.asyncio
async def test_stream_validates_usage_counters() -> None:
    """Счётчики использования проверяются и на потоке, вложенные детали не мешают."""
    handler = lambda request: sse(  # noqa: E731
        delta(content="ок"),
        json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 2,
                              "completion_tokens_details": {"reasoning_tokens": 0}}}),
        "[DONE]",
    )
    client = make_client(handler)

    response = await client.complete([{"role": "user", "content": "Hi"}], stream=True)

    assert response.usage is not None and response.usage["completion_tokens"] == 2


@pytest.mark.asyncio
async def test_stream_does_not_double_identifier_and_name() -> None:
    """Повторяющиеся id, type и name в дельтах не удваиваются, а аргументы дописываются."""
    handler = lambda request: sse(  # noqa: E731
        json.dumps({"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call_7", "type": "function",
             "function": {"name": "get_orderbook", "arguments": "{\"ticker\""}}]}}]}),
        json.dumps({"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call_7", "type": "function",
             "function": {"name": "get_orderbook", "arguments": ": \"SBER\"}"}}]}}]}),
        json.dumps({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}),
        "[DONE]",
    )
    client = make_client(handler)

    response = await client.complete([{"role": "user", "content": "Hi"}], stream=True)

    call = response.tool_calls[0]
    assert call["id"] == "call_7", "идентификатор не должен склеиваться сам с собой"
    assert call["type"] == "function"
    assert call["function"]["name"] == "get_orderbook"
    assert call["function"]["arguments"] == {"ticker": "SBER"}


@pytest.mark.asyncio
async def test_stream_parses_tail_without_trailing_newline() -> None:
    """Последний фрагмент без перевода строки не теряется и не выглядит обрывом."""
    body = 'data: {"choices": [{"delta": {"content": "хвост"}, "finish_reason": "stop"}]}'
    client = make_client(lambda request: httpx.Response(
        200, content=body.encode("utf-8"), headers={"content-type": "text/event-stream"}))

    response = await client.complete([{"role": "user", "content": "Hi"}], stream=True)

    assert response.content == "хвост"
    assert response.finish_reason == "stop"
    assert response.ttft_ms is not None


def test_reasoning_off_uses_provider_parameter() -> None:
    """Просьба «без рассуждений» переводится в параметр провайдера по адресу."""
    from app.llm.client import provider_reasoning_off

    deepseek = provider_reasoning_off("https://api.deepseek.com", {"reasoning": {"enabled": False}, "max_tokens": 5})
    assert deepseek["thinking"] == {"type": "disabled"} and "reasoning" not in deepseek
    assert deepseek["max_tokens"] == 5

    openrouter = provider_reasoning_off("https://openrouter.ai/api/v1", {"reasoning": {"enabled": False}})
    assert openrouter["reasoning"] == {"enabled": False} and "thinking" not in openrouter

    untouched = provider_reasoning_off("https://api.deepseek.com", {"max_tokens": 5})
    assert "thinking" not in untouched
