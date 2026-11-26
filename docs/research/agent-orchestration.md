# Оркестрация агента: как это делают вендоры и открытые агенты

**Статус:** исследование · **Дата фактов:** 27.11.2026 · **Владелец:** @yato21

Вопрос: как правильно построить цикл «модель → выбор инструментов → исполнение кодом → текст», если
это один сервис (Python/FastAPI), инструменты приходят по MCP, а наружу нужен короткий текст по уже
посчитанным кодом числам. Источники: официальная документация OpenAI, Anthropic, Google, Microsoft,
AWS и спецификация MCP; исходники OpenCode (`dev@82d8fc5`) и Pi (`main@9a6cbce`).

Отдельно: «Pi» в контексте агентов — это `earendil-works/pi` (ранее `badlogic/pi-mono`), набор
пакетов с агентом, LLM-API, CLI и эвалюациями. Если имелся в виду Inflection Pi (потребительский
чат-продукт), публичного кода цикла у него нет, и разбирать нечего.

## 1. Контур цикла

- Канонический контур у OpenAI — пять шагов: запрос со списком инструментов → вызов → исполнение
  кодом → второй запрос с результатом → финальный текст ([function calling](https://developers.openai.com/api/docs/guides/function-calling)).
- Anthropic формулирует то же как цикл «пока `stop_reason == "tool_use"`»; завершает любая другая
  причина: `end_turn`, `max_tokens`, `refusal` ([how tool use works](https://platform.claude.com/docs/en/agents-and-tools/tool-use/how-tool-use-works)).
- Числового «максимума шагов» в документации вендоров нет — есть требование ограничивать повторы
  самому ([handle tool calls](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls)).
- OpenCode: лимит шагов задаётся конфигом (`steps: 8` в документации); на последнем шаге инструменты
  снимаются (`toolChoice: "none"`) и модель просят ответить текстом ([llm.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/llm.ts#L279-L283), [docs](https://opencode.ai/docs/agents/)).
- Pi: лимита шагов нет вовсе; цикл завершается, когда нет вызовов и `finishTurn` не просит
  продолжения ([agent-loop.ts](https://github.com/earendil-works/pi/blob/main/packages/agent/src/agent-loop.ts#L187-L192)).

## 2. Каталог инструментов

- OpenAI: держать стартовый набор **меньше 20**; описывать назначение функции и каждого параметра;
  использовать enum и структуры; не заставлять модель заполнять то, что известно коду
  ([function calling](https://developers.openai.com/api/docs/guides/function-calling)).
- Google: активный набор **10–20**; дальше точность выбора падает, а декларации тарифицируются как
  входные токены **при каждом** запросе ([function calling](https://ai.google.dev/gemini-api/docs/function-calling)).
- Anthropic: `description` на 3–4 предложения и больше, консолидация операций в один инструмент с
  `action`, неймспейсы в именах ([define tools](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools)).
- MCP: инструмент описывается `name`, `title`, `description`, `inputSchema`, опционально
  `outputSchema` и `annotations`; аннотации недоверенны, пока не пришли от доверенного сервера
  ([MCP Tools](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)).
- OpenCode фильтрует набор политикой: скрытые имена и запрещённые действия пропускаются
  ([tool.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool.ts#L312-L335));
  Pi ограничивает набор allowlist-ом из настроек ([agent-session.ts](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/src/core/agent-session.ts#L1632-L1655)).

## 3. Ошибки инструмента и повторы

- Anthropic: ошибку возвращать модели как результат с `is_error: true` и содержательным текстом;
  невыполненный параллельный вызов всё равно возвращать; содержимое результатов считать недоверенным
  и не подмешивать в системный промпт (защита от инъекций) ([handle tool calls](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls)).
- Оба открытых проекта делают так же: OpenCode «устаканивает» ошибку как результат инструмента
  ([step.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/step.ts#L160-L162)),
  Pi гарантирует, что ошибки инструмента не бросают исключение, а приходят как `isError: true`
  ([agent-loop.ts](https://github.com/earendil-works/pi/blob/main/packages/agent/src/agent-loop.ts#L804-L856)).
- Что повторять: OpenCode ретраит `RateLimit`, `ProviderInternal`, `Transport`, `incomplete-stream`,
  но **не** `Authentication`, `QuotaExceeded`, `ContentPolicy`, `InvalidRequest`, `Timeout`
  ([errors.ts](https://github.com/anomalyco/opencode/blob/dev/packages/ai/src/schema/errors.ts#L197-L230)).
- Повторять запрос **после** начала генерации запрещено: OpenCode не делает прозрачный ретрай при
  `outputStarted` ([step.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/step.ts#L261-L265));
  OpenAI формулирует то же — «не переигрывайте запрос, начав отдавать вывод» ([rate limits](https://developers.openai.com/api/docs/guides/rate-limits)).
- `Retry-After` — минимальное ожидание, плюс джиттер; повторы ограничивать и по числу, и по общему
  времени; вложенные слои повторов опасны ([OpenAI](https://developers.openai.com/api/docs/guides/rate-limits), [AWS](https://docs.aws.amazon.com/sdkref/latest/guide/feature-retry-behavior.html)).
- Anthropic SDK по умолчанию делает 2 повтора и учитывает `x-should-retry`; повторы по исчерпанной
  квоте бессмысленны ([errors](https://platform.claude.com/docs/en/api/errors)).

## 4. Вывод, стриминг и метрики

- TTFT у OpenAI — время до первого **непустого** текстового фрагмента; измерять p50 и p95, отдельно
  логировать токены ([latency optimization](https://developers.openai.com/api/docs/guides/latency-optimization)).
- Стриминг — способ уложиться в TTFT, но он усложняет проверку вывода до показа: если нужна
  модерация, буферизовать надо порог, а не весь ответ ([streaming](https://developers.openai.com/api/docs/guides/streaming-responses)).
- OpenCode фиксирует TTFT как атрибут запроса `opencode.llm.first_output_ms`, где началом вывода
  считается текст, рассуждение, начало аргументов инструмента или сам вызов
  ([publish-llm-event.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/publish-llm-event.ts#L34-L40)).
- Pi публикует события `agent_start/turn_start/message_update/tool_execution_end` с длительностью;
  метрики TTFT в его агентном пакете **не найдено** ([types.ts](https://github.com/earendil-works/pi/blob/main/packages/agent/src/types.ts#L528-L551)).

## 5. Валидация вывода

- Схемы: `strict` у OpenAI и Anthropic, `additionalProperties: false` и все поля в `required`;
  AWS прямо перечисляет ограничения таких схем ([structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/structured-output.html)).
- Схема не отменяет проверки в коде: OpenAI и Microsoft говорят «проверяйте то, что схема не
  выражает» и «JSON может быть невалиден» ([OpenAI](https://developers.openai.com/api/docs/guides/structured-outputs), [Microsoft](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/function-calling)).
- OpenCode валидирует аргументы и результат инструмента схемой до и после исполнения, а битые
  аргументы не исполняет и отдаёт модели текстом ([runtime.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/tool/runtime.ts#L40-L80), [publish-llm-event.ts](https://github.com/anomalyco/opencode/blob/dev/packages/core/src/session/runner/publish-llm-event.ts#L51-L66)).
- Ни у OpenCode, ни у Pi **не найдено** требований ссылаться на источники или проверять утверждения.
  Ближайший переносимый приём — требование точного и уникального совпадения при правке файла у Pi
  ([edit-diff.ts](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/src/core/tools/edit-diff.ts#L299-L314)).

## 6. Контекст, безопасность, оценка

- Контекст: Anthropic предлагает серверную компакцию и точечную очистку результатов инструментов
  ([context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing)); OpenAI —
  держать префикс промпта неизменным и дописывать в конец, стабильные инструкции ставить первыми
  ([latency optimization](https://developers.openai.com/api/docs/guides/latency-optimization)).
- Безопасность: инструменты MCP по дизайну управляются моделью, поэтому нужен человек в цикле с
  правом отклонить вызов; для действий с эффектами — подтверждение ([MCP Tools](https://modelcontextprotocol.io/specification/2025-06-18/server/tools),
  [security](https://modelcontextprotocol.io/docs/2025-11-25/tutorials/security/security_best_practices)).
  Microsoft прямо предупреждает: не полагайтесь на исключение возможностей из описания функции как
  на средство защиты ([Microsoft](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/function-calling)).
- Оценка: Anthropic — критерии измеримые, порядок «точное сравнение строк → человек → LLM-грейдер»,
  и грейдер лучше брать другой моделью ([develop tests](https://platform.claude.com/docs/en/test-and-evaluate/develop-tests));
  OpenAI — eval как датасет с проверками ([evals](https://developers.openai.com/api/docs/guides/evals)).
- Детерминизм в тестах агента: OpenCode использует записанные HTTP-обмены (кассеты) и виртуальные
  часы для backoff ([recorded test](https://github.com/anomalyco/opencode/blob/dev/packages/core/test/session-runner-recorded.test.ts#L50-L58));
  Pi — подмену потоковой функции и evals с повторениями ([evals](https://github.com/earendil-works/pi/blob/main/packages/evals/README.md)).

## 7. Что берём в C-012 и что отвергаем

| Решение | Почему так |
| --- | --- |
| **Два-три хода, не цикл «пока»** | Канон OpenAI и Anthropic; в нашем случае задачу решают план вызовов и финальный текст. Жёсткая граница вместо `while` |
| **Курируемый read-only каталог 10–20 инструментов** | Размер набора рекомендован OpenAI и Google; read-only снимает весь класс рисков с побочными эффектами, о котором пишет MCP |
| **Ошибку инструмента возвращать модели** (`is_error`-подобный результат) | Anthropic и оба открытых проекта; иначе модель повторяет тот же вызов вслепую |
| **Повторов нет; при сбое — шаблон** | Ретраить после начала вывода запрещено всеми; бюджет по TTFT не выдержит ожидания `Retry-After`, а бесплатный тариф отдаёт 429 пачками. Отличается от SDK-дефолтов осознанно |
| **Стриминг внутри адаптера, полный текст наружу** | TTFT иначе не измерить (OpenAI: время до первой непустой дельты), а смена формата ответа `/check` — отдельное решение (ADR-0011 про JSON-контракт) |
| **Числа проверяет код, без «списка использованных чисел» от модели** | Самоотчёт модели не является доказательством; мы извлекаем числа из текста и сверяем с ответом расчёта. Приём Pi с точным совпадением — та же логика |
| **Шаблон — штатный путь, а не аварийный** | OpenAI прямо советует не звать модель, если ответ известен; это же снимает риск, что модель пересчитает числа |
| **Приёмка — code-based проверка** | Порядок Anthropic: точное сравнение, потом человек, потом грейдер. Наши 20 заявок и сверка чисел — первый уровень |

Отвергнуто: бесконечный цикл (Pi), лимит шагов конфигом с `toolChoice: "none"` как единственный
механизм (OpenCode — нам достаточно двух-трёх ходов), LLM-грейдер своей же моделью, а также
стриминг наружу в этом изменении.

## 8. Не подтверждено первоисточниками

- Единого требования «что именно проверять в коде» у вендоров нет: только «проверяйте то, что схема
  не выражает».
- Лимита шагов по умолчанию в коде OpenCode и любого лимита у Pi не найдено.
- Детекторов повторяющихся вызовов инструмента не найдено ни в OpenCode, ни в Pi.
- Рекомендаций по детерминизму агентных тестов (кассеты, замороженные ответы) в документации
  вендоров нет; это практика открытых проектов.
