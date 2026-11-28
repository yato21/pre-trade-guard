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
async def test_broken_json_arguments_raise_protocol_error() -> None:
    """Битый JSON в arguments — LLMProtocolError, а не тихая подмена."""
    client = make_client(
        lambda request: json_response(
            ok_payload(
                content=None,
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "func1", "arguments": "{not json"},
                    }
                ],
            )
        )
    )

    with pytest.raises(LLMProtocolError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_non_object_json_arguments_raise_protocol_error() -> None:
    """arguments-строка с JSON-массивом — LLMProtocolError."""
    client = make_client(
        lambda request: json_response(
            ok_payload(
                content=None,
                tool_calls=[
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "func1", "arguments": "[1, 2]"},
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
async def test_400_raises_validation_error_without_key() -> None:
    """400 — LLMValidationError, ключ не попадает в текст ошибки."""
    secret = "sk-secret-value"

    client = make_client(
        lambda request: httpx.Response(
            400,
            text=f"bad request for {secret}",
        ),
        api_key=secret,
    )

    with pytest.raises(LLMValidationError) as error:
        await client.complete(messages=[{"role": "user", "content": "Hi"}])

    assert secret not in str(error.value)


@pytest.mark.asyncio
async def test_429_raises_rate_limited() -> None:
    """429 — отдельный тип LLMRateLimited."""
    client = make_client(
        lambda request: httpx.Response(429, text="Too Many Requests")
    )

    with pytest.raises(LLMRateLimited):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_5xx_raises_unavailable() -> None:
    """5xx — LLMUnavailable."""
    client = make_client(
        lambda request: httpx.Response(503, text="Service Unavailable")
    )

    with pytest.raises(LLMUnavailable):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_empty_choices_raise_protocol_error() -> None:
    """Пустое choices — LLMProtocolError."""
    client = make_client(lambda request: json_response({"choices": []}))

    with pytest.raises(LLMProtocolError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_missing_choices_raise_protocol_error() -> None:
    """Ответ без choices — LLMProtocolError."""
    client = make_client(lambda request: json_response({"other": "data"}))

    with pytest.raises(LLMProtocolError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_non_json_response_raises_protocol_error() -> None:
    """Не-JSON ответ — LLMProtocolError."""
    client = make_client(lambda request: httpx.Response(200, content=b"not json"))

    with pytest.raises(LLMProtocolError):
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
async def test_tool_call_without_function_name_raises_protocol_error() -> None:
    """tool_call без имени функции — LLMProtocolError."""
    client = make_client(
        lambda request: json_response(
            ok_payload(
                content=None,
                tool_calls=[{"id": "c1", "type": "function", "function": {}}],
            )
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


def test_create_llm_client_without_config_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """Без LLM_BASE_URL или LLM_MODEL клиент не создаётся."""
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)

    assert create_llm_client() is None


def test_create_llm_client_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Конфигурация читается из окружения; пустой ключ допустим."""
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


def test_invalid_timeout_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Опечатка в LLM_TIMEOUT не роняет клиент: берётся таймаут по умолчанию."""
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.test")
    monkeypatch.setenv("LLM_MODEL", "env-model")
    monkeypatch.setenv("LLM_TIMEOUT", "not-a-number")

    client = create_llm_client()

    assert client is not None
    assert client.timeout_seconds == 5.0


def test_create_llm_client_missing_url_or_model_returns_none() -> None:
    """Пустые явные параметры не создают клиент."""
    assert create_llm_client(base_url="", model="test") is None
    assert create_llm_client(base_url="http://llm.test", model="") is None


def test_create_llm_client_with_empty_key() -> None:
    """С пустым LLM_API_KEY клиент создаётся: локальный провайдер без авторизации."""
    client = create_llm_client(
        base_url="http://llm.test",
        model="test",
        api_key="",
    )

    assert client is not None
    assert client.api_key == ""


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
async def test_invalid_usage_is_rejected() -> None:
    """usage принимает только неотрицательные целые: строка и отрицательное число — ошибка протокола."""
    for bad_usage in ({"total_tokens": "30"}, {"total_tokens": -1}, {"total_tokens": True}):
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
async def test_scalar_usage_counter_of_wrong_type_is_rejected() -> None:
    """Скалярные счётчики по-прежнему проверяются: строка вместо числа — ошибка протокола."""
    payload = ok_payload()
    payload["usage"] = {"prompt_tokens": "10", "completion_tokens": 20}
    client = make_client(lambda request: json_response(payload))

    with pytest.raises(LLMProtocolError):
        await client.complete(messages=[{"role": "user", "content": "Hi"}])


@pytest.mark.asyncio
async def test_error_detail_does_not_leak_api_key_prefix() -> None:
    """Ключ на границе обрезки не просачивается даже частично."""
    secret = "sk-abcdefghijklmnop"
    body = "x" * 290 + secret
    client = make_client(lambda request: httpx.Response(500, text=body), api_key=secret)

    with pytest.raises(LLMUnavailable) as excinfo:
        await client.complete(messages=[{"role": "user", "content": "Hi"}])

    assert "sk-abcdefg" not in str(excinfo.value)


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
async def test_stream_maps_rate_limit() -> None:
    """429 на потоковом пути даёт ту же типизированную ошибку, что и на обычном."""
    client = make_client(
        lambda request: httpx.Response(429, json={"error": {"message": "rate"}})
    )

    with pytest.raises(LLMRateLimited):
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
async def test_stream_reads_error_body_before_raising() -> None:
    """На потоке тело ошибки читается до разбора: иначе 429 подменяется ошибкой чтения."""
    client = make_client(
        lambda request: httpx.Response(429, json={"error": {"message": "много запросов"}})
    )

    with pytest.raises(LLMRateLimited) as error:
        await client.complete([{"role": "user", "content": "Hi"}], stream=True)

    assert "Rate Limit" in str(error.value)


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
