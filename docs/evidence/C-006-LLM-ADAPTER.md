# C-006-LLM-ADAPTER — доказательства

Дата: 25–26.11.2026. Изменение: [C-006-LLM-ADAPTER](../../.grace/changes/archive/C-006-LLM-ADAPTER/spec.xml).

## Что изменено

- `backend/app/llm/client.py` — асинхронный адаптер OpenAI-совместимого `chat/completions`:
  `LLMClient.complete(messages, tools)`, разбор `content` и нескольких `tool_calls`,
  `arguments` строкой-JSON или объектом, `finish_reason`, `usage`.
- Конфигурация из процессного окружения: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_TIMEOUT`.
  Без URL или модели клиент не создаётся; пустой ключ допустим и не отправляет `Authorization`.
- Типизированные ошибки под общим корнем `LLMError`: `LLMTimeout`, `LLMUnavailable`,
  `LLMRateLimited`, `LLMProtocolError`, `LLMAuthenticationError`, `LLMValidationError`,
  `LLMConfigError`. Ключ не попадает в `repr`, тексты ошибок и логи.
- `FakeLLM` — очередь ответов и исключений, запись `messages/tools`, восстановление очереди
  по `reset()`; `FakeLLMResponse` совместим с `LLMResponse`.
- `.env.example` — имена LLM-переменных без значений.
- Durable-анкоры: `M-LLM-CLIENT` в графе, `V-M-LLM-CLIENT` в верификации.

## Что было в черновике и исправлено автором

- `get_client()` передавал `LLM_API_KEY is not None` в `timeout_seconds` вместо `LLM_TIMEOUT`.
- Битый JSON в `arguments` молча превращался в `{"raw": args}` вместо `LLMProtocolError`.
- 429 и 5xx были одним типом ошибки; 429 получил отдельный `LLMRateLimited`.
- Не было проверки `message`, `function`, имени функции и типа `arguments`.
- `FakeLLM` не умел отдавать ошибки, а `reset()` не возвращал очередь.
- Лишний импорт `McpDown`/`McpTimedOut` из `app.service.errors` связывал адаптер с сервисом.
- Markup: русские имена полей контракта, смещённые маркеры `START_CONTRACT`, неполный `MODULE_MAP`.

## Что исправлено при ревью

Первый проход:

- Дубль `ConfigError` с `app.config.ConfigError` → `LLMConfigError`, теперь в иерархии `LLMError`.
- Логов не было: structlog пишет создание клиента (адрес, модель, таймаут, признак ключа)
  и каждый отказ типом и статусом; тело ответа не логируется.
- `get_client()` удалён: он не кешировал экземпляр и не закрывал `httpx`-клиент, хотя спека
  обещает один экземпляр на процесс. Жизненный цикл — у приложения (`C-012`), как у `MCPClient`.
- `tool_call` требует непустые `id` и `type`: без них провайдер не примет эхо-ответ.
- `__init__.py` больше не ссылается на номер изменения.

Второй проход (по опубликованному ревью):

- **`usage` ломал реальный ответ OpenAI.** Проверялись все значения как `int`, а провайдер
  возвращает вложенные `prompt_tokens_details`/`completion_tokens_details`. Теперь проверяются
  только скалярные счётчики `prompt_tokens`, `completion_tokens`, `total_tokens`, вложенные
  объекты сохраняются как есть. Тесты: `test_usage_with_nested_details_is_accepted`,
  `test_scalar_usage_counter_of_wrong_type_is_rejected`.
- **`_safe_detail` резал тело до маскирования ключа** — на границе 300 символов в текст ошибки
  попадал префикс ключа. Теперь сначала маскирование, потом обрезка. Тест:
  `test_error_detail_does_not_leak_api_key_prefix`.
- **Заявление «каждый отказ логируется» было неверным:** ни один `LLMProtocolError` не логировался.
  Разбор ответа вынесен в `_parse_response`, протокольные отказы логируются одним местом
  с `kind="protocol"`. Тест: `test_protocol_error_is_logged`.
- **Правка `backend/app/main.py` убрана как выходящая за scope бандла.** `ObservedWriteScope`
  и `AffectedAreas` этого изменения не включают `main.py`, и модуля графа для него нет. Экспорт
  `.env` в окружение и поля `LLM_*` в `Settings` — работа `C-012-LLM-ORCHESTRATOR`, где есть
  своя спека со своим scope. Побочно снят вопрос «экспортируется весь `.env`, включая токен»:
  в этом изменении окружение не мутируется вообще.
- Добавлены тесты на ранее непокрытые ветви разбора: не-JSON тело, JSON-массив, пустой и
  отсутствующий `choices`, не-объект `choices`, отсутствие `message`, неверный тип `content`,
  `tool_calls` не список, элемент не объект, отсутствие `function`, отсутствие имени,
  неверный тип `arguments`, `usage` не объект.

## Гейты

```text
cd backend && pytest -q
240 passed

cd backend && pytest -q tests/test_llm_client.py tests/test_llm_fake.py
56 passed

cd frontend && npx vitest run
8 files, 60 tests passed

python3 scripts/check_no_advice.py
Рекомендательных формулировок нет: проверено 2 каталога.

grace lint --path . --failOn errors
0 ошибок, 28 предупреждений (24 analysis.heuristic-confidence и 4 унаследованных
map-mismatch в backend/app/tools/* и orders/send.py — отдельная задача)
```

## Ограничения

- **Assertions изменения после архивации не воспроизводятся.** `grace lint --change
  C-006-LLM-ADAPTER --assertions target|final` требует активный бандл со статусом `approved`;
  бандл применён и перенесён в архив, поэтому команда даёт `assertion.change-not-approved`.
  Содержательная часть гейта — команды выше. На будущее: держать бандл в `active/` до финального
  гейта и переносить в архив отдельным коммитом.
- **Конфигурация из `.env` в это изменение не входит.** Адаптер читает процессное окружение,
  как записано в его спеке. Поля `LLM_*` в `Settings` и передача их в клиент при сборке
  приложения — `C-012-LLM-ORCHESTRATOR`. До этого `LLM_*` видны адаптеру только если они
  экспортированы в процессе.
- **Окружение не воспроизводится:** версии зависимостей не закреплены, на FastAPI новее 0.115
  `app.add_event_handler` удалён. Отдельное изменение, зафиксировано в [state.md](../state.md).

## Границы

Адаптер не выполняет `tool_calls`, не крутит цикл, не пишет системный промпт, не проверяет
числа и не собирает шаблонный текст. Оркестрация, лимит вызовов и фолбэк — `C-012-LLM-ORCHESTRATOR`.
Контракт `/check`, фронтенд, `backend/app/main.py` и `.grace/context` не менялись.