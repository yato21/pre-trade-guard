# C-006-LLM-ADAPTER — доказательства

Дата: 25–26.11.2026. Изменение: [C-006-LLM-ADAPTER](../../.grace/changes/archive/C-006-LLM-ADAPTER/spec.xml).

## Что изменено

- `backend/app/llm/client.py` — асинхронный адаптер OpenAI-совместимого `chat/completions`:
  `LLMClient.complete(messages, tools)`, разбор `content` и нескольких `tool_calls`,
  `arguments` строкой-JSON или объектом, `finish_reason`, `usage`.
- Конфигурация из окружения: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_TIMEOUT`.
  Без URL или модели клиент не создаётся; пустой ключ допустим и не отправляет `Authorization`.
- Типизированные ошибки: `LLMTimeout`, `LLMUnavailable`, `LLMRateLimited`, `LLMProtocolError`,
  `LLMAuthenticationError`, `LLMValidationError`, `LLMConfigError`. Ключ не попадает в `repr`,
  тексты ошибок и логи.
- `FakeLLM` — очередь ответов и исключений, запись `messages/tools`, восстановление очереди
  по `reset()`; `FakeLLMResponse` совместим с `LLMResponse`.
- `.env.example` — имена LLM-переменных без значений.
- Durable-анкоры: `M-LLM-CLIENT` в графе, `V-M-LLM-CLIENT` в верификации.

## Что было в черновике и исправлено

Черновик от 25.11 проходил только 22 теста и не проходил `grace lint`. Найдено и исправлено:

- `get_client()` передавал `LLM_API_KEY is not None` в `timeout_seconds` вместо `LLM_TIMEOUT`.
- Битый JSON в `arguments` молча превращался в `{"raw": args}` вместо `LLMProtocolError`.
- 429 и 5xx были одним типом ошибки; 429 получил отдельный `LLMRateLimited`.
- Не было проверки `message`, `function`, имени функции и типа `arguments`.
- `FakeLLM` не умел отдавать ошибки, а `reset()` не возвращал очередь.
- Лишний импорт `McpDown`/`McpTimedOut` из `app.service.errors` связывал адаптер с сервисом.
- Markup: русские имена полей контракта, смещённые маркеры `START_CONTRACT`, неполный `MODULE_MAP`.

Три ранее удалённых теста восстановлены: таймаут, `arguments` строкой, запись вызова FakeLLM.

## Что исправлено при ревью 26.11

- **`.env` не читался.** Адаптер читает `os.environ`, а `load_env_file` файл никуда не копировал,
  поэтому `LLM_*` из `.env` были невидимы и клиент молча не создавался. Теперь `create_app()`
  копирует `.env` в `os.environ` без перекрытия уже экспортированных переменных; это чинит
  конфигурацию не только для адаптера. Тест: `test_create_app_exports_env_file_without_override`.
- **Дубль `ConfigError`** с `app.config.ConfigError` → переименован в `LLMConfigError`.
- **Логов не было.** Добавлен structlog: создание клиента (адрес, модель, таймаут, признак ключа)
  и каждый отказ типом и статусом. Тело ответа провайдера не логируется. Тест на отсутствие ключа
  в событии: `test_failure_is_logged_without_api_key`.
- **`get_client()`** удалён: он не кешировал экземпляр и не закрывал `httpx`-клиент, хотя спека
  обещает один экземпляр на процесс. Жизненный цикл переходит к приложению (C-012), как у
  `MCPClient`.
- **Валидация ответа:** `usage` принимает только неотрицательные целые, `tool_call` требует
  непустые `id` и `type` — без них провайдер не примет эхо-ответ. Тесты:
  `test_invalid_usage_is_rejected`, `test_tool_call_requires_id_and_type`.
- **`__init__.py`** больше не ссылается на номер изменения.

## Гейты

```text
cd backend && pytest -q
225 passed

cd frontend && npx vitest run
8 files, 60 tests passed

python3 scripts/check_no_advice.py
Рекомендательных формулировок нет: проверено 2 каталога.

grace lint --path . --failOn errors
0 ошибок, 28 предупреждений (все — analysis.heuristic-confidence и унаследованный map-mismatch
в backend/app/tools/* и orders/send.py, отдельная задача)
```

## Ограничение: assertions изменения после архивации

`grace lint --change C-006-LLM-ADAPTER --assertions target|final` требует активный бандл со
статусом `approved`. Бандл применён и перенесён в архив одним коммитом, поэтому команда на
доставленной ветке даёт `assertion.change-not-approved`, а не зелёный результат — воспроизвести
её нельзя. Содержательная часть гейта воспроизводится командами выше. На будущее: держать бандл
в `active/` до финального гейта и архивировать отдельным коммитом (правило в CONTRIBUTING).

## Окружение

На машине @Slaik563 стоит FastAPI 0.165, где `app.add_event_handler` удалён: четыре API-файла
не собираются. На эталонной машине FastAPI 0.115.6 полный прогон зелёный. Версии зависимостей
не закреплены — отдельное изменение, зафиксировано в [state.md](../state.md).

## Границы

Адаптер не выполняет `tool_calls`, не крутит цикл, не пишет системный промпт, не проверяет
числа и не собирает шаблонный текст. Оркестрация, лимит вызовов и фолбэк — `C-012-LLM-ORCHESTRATOR`.
Контракт `/check`, фронтенд и `.grace/context` не менялись.