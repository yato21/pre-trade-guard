# START_MODULE_CONTRACT
#   PURPOSE: Асинхронный адаптер OpenAI-совместимого LLM API: один вызов complete()
#     возвращает ответ ассистента с текстом и tool_calls; конфиг из окружения;
#     типизированные ошибки; детерминированный фейк для тестов.
#   SCOPE: complete(), разбор ответа и ошибок, чтение конфигурации, FakeLLM.
#     Оркестрация, системный промпт, исполнение инструментов, проверка чисел
#     и шаблонный фолбэк — вне адаптера.
#   DEPENDS: none
#   LINKS: M-LLM-CLIENT, V-M-LLM-CLIENT
# END_MODULE_CONTRACT
#
# START_MODULE_MAP
#   LLMResponse - ответ модели с content, tool_calls, finish_reason, usage и временем до первого токена
#   LLMError - базовый класс ошибок LLM
#   LLMTimeout - таймаут вызова
#   LLMUnavailable - сервис недоступен
#   LLMRateLimited - превышен лимит запросов (429)
#   LLMProtocolError - битый протокол ответа
#   LLMAuthenticationError - ошибка аутентификации (401)
#   LLMValidationError - ошибка валидации запроса (400)
#   LLMConfigError - неполная или некорректная конфигурация клиента
#   DEFAULT_TIMEOUT_SECONDS - таймаут вызова по умолчанию
#   LLMClient - асинхронный клиент chat/completions с поддержкой инструментов
#   FakeLLMResponse - детерминированный ответ FakeLLM
#   FakeLLM - фикстурный клиент с очередью ответов и записью вызовов
#   create_llm_client - клиент с явными параметрами или из окружения
#   log - логгер адаптера: создание клиента и каждый отказ
#   RESERVED_PAYLOAD_KEYS - ключи запроса, которые нельзя переопределять через options
# END_MODULE_MAP
"""Асинхронный адаптер OpenAI-совместимого LLM API.

Предоставляет один стабильный метод `complete(messages, tools=None)`,
который делает один HTTP POST на ``{base_url}/chat/completions`` и возвращает
структурированный ответ. Все различия провайдеров инкапсулированы внутри
адаптера — оркестратор видит только типизированный интерфейс.

Конфигурация читается из окружения; отсутствие обязательных переменных не
роняет приложение, а означает отключённого провайдера (клиент не создаётся).
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from typing import Any

import httpx
import structlog

log = structlog.get_logger("llm")

DEFAULT_TIMEOUT_SECONDS = 5.0

# Ключи запроса, которые вызывающий не вправе переопределять через options:
# иначе можно подменить модель, историю или отключить разбор ответа.
RESERVED_PAYLOAD_KEYS = frozenset({"model", "messages", "stream", "tools"})


# ── Типы ответов ──────────────────────────────────────────────────────────


class LLMResponse:
    """Ответ от LLM-модели."""

    def __init__(
        self,
        content: str | None,
        tool_calls: list[dict[str, Any]] | None,
        finish_reason: str | None,
        usage: dict[str, Any] | None,
        ttft_ms: float | None = None,
    ) -> None:
        self.content = content
        self.tool_calls = tool_calls or []
        self.finish_reason = finish_reason
        # Время до первого непустого текстового фрагмента: заполняется только на потоке.
        self.ttft_ms = ttft_ms
        self.usage = usage or {}


class LLMError(RuntimeError):
    """Базовый класс ошибок LLM."""

    pass


class LLMTimeout(LLMError):
    """Превышение таймаута при вызове LLM."""


class LLMUnavailable(LLMError):
    """LLM-сервис недоступен (сетевая ошибка, 5xx)."""


class LLMRateLimited(LLMUnavailable):
    """LLM вернул 429: превышен лимит запросов.

    Наследует LLMUnavailable осознанно: для оркестратора это один класс
    временных отказов. Чтобы отличить лимит от прочих, ловить LLMRateLimited
    нужно раньше LLMUnavailable.
    """


class LLMProtocolError(LLMError):
    """Битый протокол ответа от LLM (некорректный JSON и т.п.)."""


class LLMAuthenticationError(LLMError):
    """Ошибка аутентификации (401)."""


class LLMValidationError(LLMError):
    """Ошибка валидации запроса (400)."""


class LLMConfigError(LLMError):
    """Ошибка конфигурации LLM-клиента.

    Наследует LLMError, чтобы вызывающий ловил один корень. Фабрика
    create_llm_client() превращает её в None: без конфигурации адаптер отключён.
    """


# ── Конфигурация ──────────────────────────────────────────────────────────


def _env_timeout(value: str | None) -> float:
    """Разобрать LLM_TIMEOUT, не роняя приложение из-за опечатки."""
    if not value:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        timeout = float(value)
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS
    return timeout if timeout > 0 else DEFAULT_TIMEOUT_SECONDS


def _config_from_env() -> tuple[str | None, str | None, float, str | None]:
    """Вернуть base_url, model, timeout и api_key из окружения."""
    return (
        os.environ.get("LLM_BASE_URL") or None,
        os.environ.get("LLM_MODEL") or None,
        _env_timeout(os.environ.get("LLM_TIMEOUT")),
        os.environ.get("LLM_API_KEY"),
    )


# ── Основной клиент ───────────────────────────────────────────────────────


class LLMClient:
    """Асинхронный клиент completions OpenAI-совместимого API.

    Одиночный вызов `complete(messages, tools=None)` делает один HTTP POST
    на ``{base_url}/chat/completions`` и возвращает структурированный ответ.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        api_key: str | None = None,
    ) -> None:
        if not base_url:
            raise LLMConfigError("LLM_BASE_URL не задан")
        if not model:
            raise LLMConfigError("LLM_MODEL не задан")

        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.api_key = api_key
        self._httpx_client: httpx.AsyncClient | None = None
        log.info(
            "llm_client_created",
            base_url=self.base_url,
            model=self.model,
            timeout_seconds=self.timeout_seconds,
            api_key_configured=bool(self.api_key),
        )

    def __repr__(self) -> str:
        """Не показывать ключ в repr и логах."""
        return (
            f"LLMClient(base_url={self.base_url!r}, model={self.model!r}, "
            f"timeout_seconds={self.timeout_seconds!r})"
        )

    @property
    def _http_client(self) -> httpx.AsyncClient:
        """Переиспользуемый httpx.AsyncClient (создаётся при первом обращении)."""
        if self._httpx_client is None:
            self._httpx_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout_seconds),
                headers=self._default_headers(),
            )
        return self._httpx_client

    def _default_headers(self) -> dict[str, str]:
        """Заголовки запроса; при пустом ключе Authorization не отправляется."""
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _safe_detail(self, text: str, limit: int = 300) -> str:
        """Вычистить ключ, затем обрезать тело ошибки.

        Порядок важен: если сначала обрезать, ключ на границе limit сохранится
        частично и попадёт в текст ошибки.
        """
        masked = text.replace(self.api_key, "***") if self.api_key else text
        return masked[:limit]

    # START_CONTRACT: complete
    #   PURPOSE: Один HTTP POST на chat/completions и разбор ответа.
    #   INPUTS: { messages: list[dict] - история диалога,
    #             tools: list[dict] | None - инструменты,
    #             options: Mapping | None - доп. поля запроса (reasoning, max_tokens, temperature);
    #               model, messages, stream и tools переопределять нельзя }
    #   OUTPUTS: { LLMResponse - content, tool_calls, finish_reason, usage }
    #   SIDE_EFFECTS: [HTTP POST]
    # END_CONTRACT: complete
    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        options: Mapping[str, Any] | None = None,
        stream: bool = False,
    ) -> LLMResponse:
        """Вызвать модель один раз и вернуть ответ.

        Args:
            messages: История сообщений в формате OpenAI chat.
            tools: Инструменты (function declarations). Оркестратор сам
                обрабатывает tool_calls; адаптер только возвращает их.
            options: Дополнительные поля запроса провайдеру, например
                ``{"reasoning": {"enabled": False}, "max_tokens": 200}``.
                Их собирает оркестратор из своей конфигурации, а не пользователь.
                Ключи model, messages, stream и tools переопределять нельзя.
            stream: Читать ответ потоком. Нужен ради времени до первого токена:
                на нестриминговом пути его измерить нечем.

        Returns:
            LLMResponse с полями content, tool_calls, finish_reason, usage и ttft_ms.

        Raises:
            LLMTimeout: если ответ не получен за отведённое время.
            LLMUnavailable: при сетевых ошибках или 5xx.
            LLMRateLimited: при 429.
            LLMProtocolError: если ответ нельзя разобрать или поток оборван.
            LLMAuthenticationError: если вернулась 401.
            LLMValidationError: если вернулась 400.
            ValueError: если options пытаются переопределить ключи запроса.
        """
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
        if options:
            reserved = RESERVED_PAYLOAD_KEYS.intersection(options)
            if reserved:
                raise ValueError(
                    f"options не должны переопределять {sorted(reserved)}"
                )
            payload.update(options)

        try:
            if stream:
                return await self._complete_streaming(url, payload)
            response = await self._http_client.post(url, json=payload)
        except httpx.TimeoutException as error:
            log.warning("llm_error", kind="timeout", timeout_seconds=self.timeout_seconds)
            raise LLMTimeout(
                f"Таймаут вызова LLM после {self.timeout_seconds} с"
            ) from error
        except httpx.ConnectError as error:
            log.warning("llm_error", kind="connect")
            raise LLMUnavailable(
                f"Не удалось соединиться с LLM: {error}"
            ) from error
        except httpx.HTTPError as error:
            log.warning("llm_error", kind="transport")
            raise LLMUnavailable(
                f"HTTP-ошибка при вызове LLM: {error}"
            ) from error

        self._raise_for_status(response)
        try:
            return self._parse_response(response)
        except LLMProtocolError as error:
            log.warning("llm_error", kind="protocol", detail=str(error)[:200])
            raise

    def _raise_for_status(self, response: httpx.Response) -> None:
        """Перевести статус провайдера в типизированную ошибку адаптера."""
        if response.status_code == 401:
            log.warning("llm_error", kind="auth", status=401)
            raise LLMAuthenticationError(
                "Ошибка аутентификации у LLM-провайдера (401)"
            )
        if response.status_code == 400:
            log.warning("llm_error", kind="validation", status=400)
            raise LLMValidationError(
                f"Ошибка валидации запроса к LLM (400): "
                f"{self._safe_detail(response.text)}"
            )
        if response.status_code == 429:
            log.warning("llm_error", kind="rate_limited", status=429)
            raise LLMRateLimited(
                f"LLM вернул 429 (Rate Limit): "
                f"{self._safe_detail(response.text)}"
            )
        if response.status_code >= 500:
            log.warning("llm_error", kind="server", status=response.status_code)
            raise LLMUnavailable(
                f"LLM-сервер вернул ошибку {response.status_code}: "
                f"{self._safe_detail(response.text)}"
            )
        if response.status_code >= 400:
            log.warning("llm_error", kind="client", status=response.status_code)
            raise LLMUnavailable(
                f"LLM-сервер вернул ошибку {response.status_code}: "
                f"{self._safe_detail(response.text)}"
            )

    async def _complete_streaming(
        self, url: str, payload: Mapping[str, Any]
    ) -> LLMResponse:
        """Прочитать поток и собрать из дельт тот же ответ, что даёт обычный путь."""
        started = time.monotonic()
        content_parts: list[str] = []
        tool_fragments: dict[int, dict[str, Any]] = {}
        finish_reason: str | None = None
        usage: dict[str, Any] | None = None
        ttft_ms: float | None = None
        finished = False
        protocol_error: LLMProtocolError | None = None

        async with self._http_client.stream("POST", url, json=dict(payload)) as response:
            self._raise_for_status(response)
            # Читаем байты и режем строки сами: вложенные генераторы httpx при раннем
            # выходе остаются незакрытыми, а мы всё равно должны дочитать поток до конца.
            buffer = ""
            async for chunk in response.aiter_bytes():
                if finished:
                    continue
                buffer += chunk.decode("utf-8", errors="replace")
                while "\n" in buffer:
                    raw_line, buffer = buffer.split("\n", 1)
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:") :].strip()
                    if data == "[DONE]":
                        finished = True
                        continue
                    try:
                        parsed = self._parse_chunk(data)
                    except LLMProtocolError as error:
                        # Не бросаем сразу: сначала дочитываем поток, иначе не закрыть генератор.
                        protocol_error = error
                        finished = True
                        continue
                    choices = parsed.get("choices") or []
                    if choices:
                        choice = choices[0] if isinstance(choices[0], dict) else {}
                        delta = choice.get("delta") or {}
                        piece = delta.get("content")
                        if isinstance(piece, str) and piece:
                            if ttft_ms is None:
                                ttft_ms = (time.monotonic() - started) * 1000
                            content_parts.append(piece)
                        self._accumulate_tool_calls(tool_fragments, delta.get("tool_calls"))
                        reason = choice.get("finish_reason")
                        if isinstance(reason, str):
                            finish_reason = reason
                    if isinstance(parsed.get("usage"), dict):
                        usage = parsed["usage"]

        if protocol_error is not None:
            log.warning("llm_error", kind="protocol", detail=str(protocol_error)[:200])
            raise protocol_error

        if finish_reason is None and not finished:
            log.warning("llm_error", kind="protocol", detail="stream ended without finish")
            raise LLMProtocolError("Поток LLM оборван без признака завершения")

        return LLMResponse(
            content="".join(content_parts) if content_parts else None,
            tool_calls=self._parse_tool_calls(self._collect_tool_calls(tool_fragments)),
            finish_reason=finish_reason,
            usage=self._validate_usage(usage),
            ttft_ms=ttft_ms,
        )

    def _parse_chunk(self, data: str) -> dict[str, Any]:
        try:
            chunk = json.loads(data)
        except (json.JSONDecodeError, ValueError) as error:
            raise LLMProtocolError(f"Битый фрагмент потока LLM: {data[:120]}") from error
        if not isinstance(chunk, dict):
            raise LLMProtocolError("Фрагмент потока LLM не является объектом")
        return chunk

    @staticmethod
    def _accumulate_tool_calls(
        fragments: dict[int, dict[str, Any]], raw_calls: Any
    ) -> None:
        """Склеить вызовы инструментов: аргументы приходят фрагментами строки."""
        if not isinstance(raw_calls, list):
            return
        for raw_call in raw_calls:
            if not isinstance(raw_call, dict):
                continue
            index = raw_call.get("index")
            position = index if isinstance(index, int) else len(fragments)
            slot = fragments.setdefault(
                position, {"id": "", "type": "", "name": "", "arguments": ""}
            )
            if isinstance(raw_call.get("id"), str):
                slot["id"] += raw_call["id"]
            if isinstance(raw_call.get("type"), str):
                slot["type"] += raw_call["type"]
            function = raw_call.get("function")
            if isinstance(function, dict):
                if isinstance(function.get("name"), str):
                    slot["name"] += function["name"]
                if isinstance(function.get("arguments"), str):
                    slot["arguments"] += function["arguments"]

    @staticmethod
    def _collect_tool_calls(fragments: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "id": slot["id"],
                "type": slot["type"],
                "function": {"name": slot["name"], "arguments": slot["arguments"]},
            }
            for _, slot in sorted(fragments.items())
        ]

    def _parse_response(self, response: httpx.Response) -> LLMResponse:
        """Разобрать тело ответа в LLMResponse: любое отклонение формы — LLMProtocolError."""
        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError) as error:
            raise LLMProtocolError(
                f"LLM вернул не-JSON ответ: {self._safe_detail(response.text)}"
            ) from error

        if not isinstance(data, dict):
            raise LLMProtocolError("LLM вернул JSON не-объект")

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMProtocolError(
                "LLM вернул ответ без поля choices или оно пустое"
            )

        choice = choices[0]
        if not isinstance(choice, dict):
            raise LLMProtocolError("Элемент choices не является объектом")

        message = choice.get("message")
        if not isinstance(message, dict):
            raise LLMProtocolError("В ответе LLM нет объекта message")

        content = message.get("content")
        if content is not None and not isinstance(content, str):
            raise LLMProtocolError("Поле content не является строкой или null")

        raw_tool_calls = message.get("tool_calls")
        tool_calls = self._parse_tool_calls(raw_tool_calls)

        finish_reason = choice.get("finish_reason")
        usage = self._validate_usage(data.get("usage"))

        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason if isinstance(finish_reason, str) else None,
            usage=usage,
        )

    @staticmethod
    def _validate_usage(usage: Any) -> dict[str, Any] | None:
        """Проверить счётчики использования: вложенные детали провайдера не трогаем."""
        if usage is None:
            return None
        if not isinstance(usage, dict):
            raise LLMProtocolError("Поле usage не является объектом")
        for counter in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = usage.get(counter)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise LLMProtocolError(
                    f"usage.{counter} не является неотрицательным целым числом"
                )
        return usage

    @staticmethod
    def _parse_tool_calls(raw_tool_calls: Any) -> list[dict[str, Any]]:
        """Разобрать tool_calls: arguments строкой-JSON или объектом."""
        if raw_tool_calls is None:
            return []
        if not isinstance(raw_tool_calls, list):
            raise LLMProtocolError("Поле tool_calls не является списком")

        parsed_calls: list[dict[str, Any]] = []
        for raw_call in raw_tool_calls:
            if not isinstance(raw_call, dict):
                raise LLMProtocolError("Элемент tool_calls не является объектом")

            call_id = raw_call.get("id")
            if not isinstance(call_id, str) or not call_id:
                raise LLMProtocolError("В tool_call нет непустого id")
            call_type = raw_call.get("type")
            if not isinstance(call_type, str) or not call_type:
                raise LLMProtocolError("В tool_call нет непустого type")

            function = raw_call.get("function")
            if not isinstance(function, dict):
                raise LLMProtocolError("В tool_call нет объекта function")

            name = function.get("name")
            if not isinstance(name, str) or not name:
                raise LLMProtocolError("В tool_call нет имени функции")

            raw_arguments = function.get("arguments")
            if raw_arguments is None:
                arguments: dict[str, Any] = {}
            elif isinstance(raw_arguments, dict):
                arguments = raw_arguments
            elif isinstance(raw_arguments, str):
                try:
                    arguments = json.loads(raw_arguments)
                except (json.JSONDecodeError, ValueError) as error:
                    raise LLMProtocolError(
                        f"Битый JSON в arguments функции {name}"
                    ) from error
                if not isinstance(arguments, dict):
                    raise LLMProtocolError(
                        f"arguments функции {name} не является объектом"
                    )
            else:
                raise LLMProtocolError(
                    f"arguments функции {name} имеет неверный тип"
                )

            parsed_calls.append(
                {
                    "id": call_id,
                    "type": call_type,
                    "function": {"name": name, "arguments": arguments},
                }
            )

        return parsed_calls

    async def close(self) -> None:
        """Закрыть внутренний httpx-клиент."""
        if self._httpx_client is not None:
            await self._httpx_client.aclose()
            self._httpx_client = None


# ── FakeLLM для тестов ────────────────────────────────────────────────────


class FakeLLMResponse(LLMResponse):
    """Ответ FakeLLM — детерминирован для тестов."""

    def __init__(
        self,
        content: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        finish_reason: str | None = "stop",
        usage: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage
            or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )


class FakeLLM:
    """Детерминированный фикстурный LLM для тестов оркестратора.

    Хранит очередь предварительно заданных ответов или исключений. Каждый
    вызов complete() отдаёт следующий элемент очереди и записывает вызов
    (messages, tools) для последующей проверки.
    """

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
        options: Mapping[str, Any] | None = None,
    ) -> LLMResponse:
        """Вернуть следующий ответ из очереди, бросить заданную ошибку или фолбэк."""
        self._call_log.append(
            {
                "messages": messages,
                "tools": tools,
                "options": dict(options) if options else None,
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
        """Вернуть записанные вызовы для проверок в тестах."""
        return list(self._call_log)

    def reset(self) -> None:
        """Вернуть очередь в исходное состояние и очистить журнал вызовов."""
        self._queue = list(self._initial_queue)
        self._call_log.clear()


# ── Фабрики ───────────────────────────────────────────────────────────────


def create_llm_client(
    base_url: str | None = None,
    model: str | None = None,
    timeout_seconds: float | None = None,
    api_key: str | None = None,
) -> LLMClient | None:
    """Создать LLMClient с явными параметрами или из окружения.

    Возвращает None, если нет базового URL или модели: приложение и /health
    продолжают работать, а оркестратор уходит в шаблонный фолбэк.
    """
    env_base_url, env_model, env_timeout, env_api_key = _config_from_env()

    resolved_base_url = base_url if base_url is not None else env_base_url
    resolved_model = model if model is not None else env_model
    resolved_timeout = (
        timeout_seconds if timeout_seconds is not None else env_timeout
    )
    resolved_api_key = api_key if api_key is not None else env_api_key

    if not resolved_base_url or not resolved_model:
        return None

    try:
        return LLMClient(
            base_url=resolved_base_url,
            model=resolved_model,
            timeout_seconds=resolved_timeout,
            api_key=resolved_api_key,
        )
    except LLMConfigError:
        return None

