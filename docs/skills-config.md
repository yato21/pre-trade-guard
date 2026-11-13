# Конфигурация скиллов: GRACE + mattpocock/skills

Дата: 13.11.2026. Основа — [osovv/grace-marketplace](https://github.com/osovv/grace-marketplace) (15 скиллов) + [mattpocock/skills](https://github.com/mattpocock/skills) (10 из 39).

## 1. Принцип отбора

GRACE — владелец процесса. У него единственного есть машиночитаемое состояние проекта (`.grace/`), неизменяемые утверждённые планы, проверки `grace lint` и реестр доказательств `V-M-*`. Всё, что дублирует этот контур, отбрасывается.

Второй критерий: **все скиллы должны вызываться моделью**. Ручной вызов (`disable-model-invocation: true`) для нас равен удалению — скилл не попадает в каталог и никогда не срабатывает. Поэтому в наборе нет ни одного ручного скилла: три, которые upstream поставляет как команды, переведены в авторежим, а два, которые лечились ручным режимом от конфликта, удалены.

Из mattpocock берём только то, у чего в GRACE нет владельца:

1. **Работы, которых в GRACE нет** — исследование, PR-описание, мастер доступов, опросник эксперту, передача контекста.
2. **Техника без артефактов** — прототип, словарь глубоких модулей.

## 2. Взято (10)

| Скилл | Зачем |
|---|---|
| `research` | сбор фактов по первичным источникам в отдельный md, работа в фоне |
| `pr` | тело PR: что изменилось, доказательства до/после, риск мержа |
| `wizard` | интерактивный bash для шагов, доступных только человеку: токены, секреты CI, чужие дашборды |
| `prototype` | выбрасываемый прототип под конкретный вопрос: модель состояния или вид экрана |
| `code-review` | ревью дифа по двум осям, двумя параллельными субагентами |
| `codebase-design` | словарь глубоких модулей: интерфейс, шов, глубина, рычаг |
| `domain-modeling` | термины в `GLOSSARY.md`, решения в `docs/adr/` |
| `handoff` | сжатие сессии в документ для следующего агента |
| `to-questionnaire` | опросник для того, кто знает больше: эксперты банка, владельцы данных |
| `wait-what` | «переформулируй, я не понял» |

## 3. Не взято (29) и почему

| Группа | Скиллы | Причина |
|---|---|---|
| Второй жизненный цикл | `to-spec`, `to-tickets`, `implement`, `implement-spec`, `wayfinder`, `triage`, `setup-matt-pocock-skills` | спека, тикеты и исполнение уже у GRACE; эти делают источником истины трекер вместо `spec.xml` |
| Дубль с более слабой приёмкой | `tdd`, `diagnosing-bugs` | метод полезный, но у GRACE приёмка жёстче: тест — доказательство только как `V-M-*`, отладка идёт от графа, а не от свободного цикла. В ручном режиме оба бесполезны, в авто — спорят за триггер |
| Мета и маршрутизация | `ask-matt`, `writing-for-agents`, `retro` | `ask-matt` рекламирует отсутствующие скиллы; `writing-for-agents` переписывает `AGENTS.md`, которым владеет `grace-init`; `retro` на него опирается |
| Архитектурные сканеры | `improve-codebase-architecture`, `grill-with-docs` | пересекаются с `grace-refresh` и `grace-refactor`; `grill-with-docs` пишет ADR мимо `design-context.xml` |
| Интервью | `grilling`, `grill-me` | `grace-spec` уже опрашивает по одному вопросу |
| Инкубатор | `chief-of-staff`, `claude-handoff`, `loop-me`, `setup-ts-deep-modules`, `software-factory`, `writing-beats`, `writing-fragments`, `writing-shape` | бета, не входит в поставляемый набор, часть под TypeScript и Claude Code |
| Замороженное | `git-guardrails-claude-code`, `migrate-to-shoehorn`, `scaffold-exercises`, `setup-pre-commit` | `misc/` не поддерживается; хуки Claude Code и Husky нам не подходят |
| Не по теме | `teach` | обучающий скилл, к продукту не относится |

## 4. Кто чем владеет

| Работа | Владелец | Правило |
|---|---|---|
| Спека и план | `grace-spec` → `grace-plan` | других владельцев нет |
| Исполнение | `grace-execute` | тесты пишутся внутри задач плана |
| Тесты как доказательство | `grace-verification` | `V-M-*`, команды, маркеры — только здесь |
| Ревью кода | `code-review` + `grace-reviewer` | `code-review` — диф и стандарты, `grace-reviewer` — целостность `.grace` |
| Отладка | `grace-fix` | единственный владелец |
| Архитектура | `.grace/graph` | `codebase-design` даёт только словарь |
| Документация | `.grace/context/*.xml` (нормативно) | `GLOSSARY.md`, `docs/adr/` — пояснительно |
| Прототип | `prototype` | ветка + указатель в `design-context.xml` |
| Факты извне | `research` | складывать в `docs/research/` |

## 5. Внесённые правки

| Файл | Правка |
|---|---|
| `code-review/SKILL.md` | спека — из `.grace/changes/active/C-*/spec.xml` вместо трекера; стандарты — из `.grace/context/principles.xml`; убрано требование запустить `setup-matt-pocock-skills` |
| `prototype/SKILL.md` | указатель на ветку — в `design-context.xml`, не в issue |
| `domain-modeling/SKILL.md` | раздел «Границы с GRACE»: ADR и глоссарий не подменяют `.grace/context` |
| `handoff/SKILL.md` | снят ручной режим |
| `to-questionnaire/SKILL.md` | снят ручной режим; файл пишется в `docs/questions/`, а не в корень |
| `wait-what/SKILL.md` | снят ручной режим |

Правки накладывает `scripts/install_mp_skills.py` — он же обновляет набор из upstream.

## 6. Совместимость с DSH

- Все 25 скиллов доступны модели: 15 GRACE + 10 mattpocock, ручных нет.
- CLI `grace` 4.2.1 установлена глобально (`~/.bun/bin/grace`), версия совпадает с набором скиллов. Без неё `grace-status` и `grace-cli` нерабочие, а гейты `baseline|target|final` вырождаются в ручную сверку XML.
- `code-review`, `research`, `prototype` запускают субагентов — DSH это умеет.
- `argument-hint` у `handoff` и `to-questionnaire` игнорируется, на работу не влияет.
- Каталог: 25 описаний вместо 15 у чистого GRACE.

## 7. Когда пересматривать

- Если появится GitHub Issues как рабочий трекер — вернуть `to-tickets` и `triage`, но сначала решить, что источник истины: `spec.xml` или issue.
- Если `grace-spec` начнёт буксовать на сложных темах — добавить `grilling`: артефактов не пишет, конфликта нет.
- Если понадобится TDD-дисциплина — просить не скилл, а конкретный приём: швы, вертикальные срезы, антипаттерны (всё это есть в upstream `tdd/tests.md` и `tdd/mocking.md`).
