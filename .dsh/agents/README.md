# Пресеты подагентов

Четыре роли, под которые лид нарезает работу при `grace-execute`. Это тексты промптов, а не конфигурация рантайма:
нативные agent presets в DSH — это строки бандла профиля (`agent-preset-registry`), они эти файлы не читают.
Лид берёт нужный файл целиком, добавляет execution packet и отдаёт подагенту в `subagent` (свежий контекст)
или `subagent_fork` (когда нужен контекст диалога).

## Кто есть кто

| Файл | Когда | Пишет в репозиторий |
|---|---|---|
| [module-implementer.md](module-implementer.md) | одна задача `T-0xx` из утверждённого плана | да, только свой `ObservedWriteScope` |
| [fixer.md](fixer.md) | один failure packet по уже сданной задаче | да, минимальная правка в том же scope |
| [contract-reviewer.md](contract-reviewer.md) | после каждой задачи с кодом | нет |
| [verification-reviewer.md](verification-reviewer.md) | после каждой задачи с кодом и перед финальным гейтом | нет |

## Execution packet

Подагент не видит наш диалог. Пакет обязан быть самодостаточным:

```
C-ID:            C-001
Задача:          T-004
Модуль:          M-MARKET-SNAPSHOT
Файл модуля:     backend/app/market/snapshot.py
Контракт:        выдержка из spec.xml (разделы Contract, Formulas, Thresholds) и plan.xml (критерии T-004)
Зависимости:     M-MCP-CLIENT (публичная поверхность: call_tool(name, args), источники, ошибки)
Scope записи:    backend/app/market/snapshot.py, backend/tests/test_market_snapshot.py
Не трогать:      остальные файлы backend, .grace, src/, docs/
Команда:         cd backend && pytest -q tests/test_market_snapshot.py
Доказательства:  вывод команды, дельта M-* и V-M-*, допущения
```

Пакет без контракта, scope и команды — брак: воркер начнёт догадываться, а догадка в GRACE запрещена.

## Правила, общие для всех пресетов

- `spec.xml` нормативен, `design-context.xml` — пояснение; при расхождении прав `spec.xml`.
- `DurableScope`, `ObservedWriteScope`, `BaselineAssertions`, `TargetAssertions` — границы, а не пожелания.
- Утверждённый `plan.xml`, XML-статусы и assertions не меняются никем, кроме контролёра.
- `.grace/graph` и `.grace/verification` правит только контролёр; воркеры возвращают дельту предложением.
- Новые зависимости — только из `technology.xml`; деньги — `Decimal`; тексты без рекомендаций.
- В C-001 нет LLM и ML: вероятность — только эмпирическая частота по формуле спеки.
- Одновременно не больше двух-трёх подагентов, и только там, где `grace lint --parallel-preflight` чист.
- Один активный бандл на прогон: пока C-001 не применён, новых `C-*` не заводим.

## Соответствие задачам C-001

`T-002`…`T-011` — по одному `module-implementer` на задачу, затем пара ревьюеров.
`T-012` и `T-013` — `module-implementer` с фикстурами и замерами; `T-014` — `module-implementer` по документации.
`T-015` (durable-состояние) лид делает сам: это общий артефакт, а не модуль.

## Где лежит решение

Сами пресеты — инструмент процесса, а не состояние продукта, поэтому они вне `C-001` и его `ObservedWriteScope`.
После создания их надо закоммитить отдельным коммитом: иначе `grace status` покажет необъяснённый дрейф,
а исполнитель по правилу `grace-execute` обязан на нём остановиться.
