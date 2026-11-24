# GRACE 4 Project Engineering Protocol

## Keywords
pre-trade risk, order execution, slippage, implementation shortfall, margin, T-Invest MCP, retail brokerage, AI agent

## Annotation
Проверка заявки до отправки на биржу: последствия сделки в цифрах и варианты исполнения

## GRACE 4 Source of Truth

This project uses the GRACE 4 `.grace` artifact model.

- Product and technical context: `.grace/context/*.xml`
- Current graph projection source: `.grace/graph/index.xml` plus routed graph documents such as `.grace/graph/main.xml`
- Current verification projection source: `.grace/verification/index.xml` plus routed verification documents such as `.grace/verification/main.xml`
- Active work: `.grace/changes/active/C-*/spec.xml` and `.grace/changes/active/C-*/plan.xml`
- Completed or terminal work: `.grace/changes/archive/C-*/*`

Legacy `docs/*.xml` files are not GRACE 4 state. If legacy GRACE 3 docs appear, use `grace-migrate`; do not silently validate, convert, or delete them.

## Documentation Map

Markdown in `docs/` is narrative, not GRACE state. Read in this order:

1. `docs/brief.md` — product, invariants, accepted defaults, what not to do.
2. `docs/state.md` — what actually works, with measurements and limits. Derived from `.grace` and tests; when they disagree, `.grace` wins.
3. `docs/roadmap.md` — current stage and next two weeks. Not a `plan.xml`.
4. `docs/board.md` — who is doing what, in which window (day/night), and what waits for a decision.
5. `docs/decisions/` — why it is built this way. A decision is superseded only by a new ADR.
6. `docs/research/` — facts with sources; `docs/evidence/` — per-change proof, never edited after publication.
7. `docs/archive/` — frozen. Do not read unless a human asks.

Documentation rules:

- One fact, one place. Do not restate `.grace` or code contracts in prose; link them.
- Every document carries status, date and owner.
- Active document is at most 150 lines; longer means it is two documents. Research files are dated snapshots (status «исследование»), allowed up to 300 lines; new research is split by question, not by date. Evidence files carry the run date inside and need no header.
- Numbers in `docs/state.md` only, with the date of measurement.
- A doc change ships in the same pull request as the code it describes.
- Values marked as defaults in `brief.md` are tuning knobs, not commitments: change them by measurement and record the new value in `state.md`.
- Workflow details: `CONTRIBUTING.md`.

## Workflow Rules

1. Do not implement source behavior before an approved active `GraceChangeSpec` and `GraceChangePlan` exist, unless the user explicitly requests a small direct fix.
2. Treat `spec.xml` as normative. Treat `design-context.xml` as explanatory memory only.
3. Before execution, check `BaselineAssertions`, `TargetAssertions`, `DurableScope`, and `ObservedWriteScope` in the plan.
4. Update durable `.grace` graph and verification state only as part of the approved change lifecycle.
5. Never store transient run state by mutating approved XML statuses. Runtime states are derived from current files, assertions, and scopes.

## Semantic Anchor Rules

- GRACE semantic anchors are XML tags, never attributes: use `<M-EXAMPLE />`, not `<Module ref="M-EXAMPLE" />`.
- Module IDs use `M-*`; data-flow IDs use `DF-*`; graph document wrappers use `GD-*`; verification entries use deterministic `V-M-*`; verification document wrappers use `VD-*`; change bundles use `C-*`.
- Code-level semantic markup remains grep-stable: `START_MODULE_CONTRACT`, `START_MODULE_MAP`, `START_CONTRACT:`, `START_BLOCK_`, and `START_CHANGE_SUMMARY`.

## Grep-First Navigation

1. Locate module ownership through `.grace/graph/index.xml`, then open the routed graph document.
2. Locate verification through `.grace/verification/index.xml`, then open the routed verification document.
3. Locate active work through `.grace/changes/active/C-*`.
4. Use file-local `LINKS:` fields and `START_BLOCK_` anchors to narrow code reads before loading whole files.

## CLI Checks

- `grace lint --path .` validates `.grace` grammar, projections, assertions, lifecycle locations, and scope overlaps.
- `grace status --path .` summarizes durable and operational GRACE 4 health.
- `grace module`, `grace verification`, and `grace file` navigate graph, verification, and file-local anchors.

## File-Local Markup Reference

```ts
// START_MODULE_CONTRACT
//   PURPOSE: [What this module does]
//   SCOPE: [Bounded responsibility]
//   DEPENDS: [M-* dependencies or none]
//   LINKS: [Related M-* and V-M-* anchors]
// END_MODULE_CONTRACT
//
// START_MODULE_MAP
//   exportedSymbol - one-line responsibility
// END_MODULE_MAP
//
// START_CONTRACT: functionName
//   PURPOSE: [What it does]
//   INPUTS: { paramName: Type - description }
//   OUTPUTS: { ReturnType - description }
//   SIDE_EFFECTS: [External state changes or none]
// END_CONTRACT: functionName
//
// START_BLOCK_EXAMPLE
// ... implementation slice ...
// END_BLOCK_EXAMPLE
```

## Skills

В `.dsh/skills` 25 скиллов: 15 `grace-*` — обязательный цикл, описан выше. Остальные 10 установлены из
mattpocock/skills и переустанавливаются `python3 scripts/install_mp_skills.py`; правки под проект живут
в его `PATCHES` и `REPLACE_ALL`, а не в файлах скиллов — при переустановке файлы перезаписываются.

| Скилл | Когда |
| --- | --- |
| `code-review` | перед PR, после зелёных проверок |
| `research` | нужны факты с источниками, а не пересказ |
| `pr` | тело PR по шаблону |
| `domain-modeling` | новый термин в `GLOSSARY.md` или новый ADR |
| `codebase-design` | границы модулей, глубина интерфейса |
| `handoff` | передать контекст другому агенту |
| `wizard` | пошаговая инструкция для человека: доступы, сертификаты |
| `prototype`, `to-questionnaire`, `wait-what` | личный инструментарий, в процессе не обязательны |

Пресеты подагентов — `.dsh/agents/README.md`: `module-implementer`, `fixer`, `contract-reviewer`,
`verification-reviewer`.

## Границы автономии

```
Ты ведёшь реализацию. Продукт и границы заданы в .grace/context и spec.xml,
менять их можно только через grace-spec.

Перед задачей прочитай spec.xml, свой plan.xml и design-context.xml.

Утверждённый plan.xml не редактируется. Изменение плана — это новая спека,
новый план, а старый помечается заменённым. Править утверждённые assertions,
scopes и задачи на месте нельзя.

design-context дополняй, но каждое решение сверяй с уже записанными. Если новое
противоречит старому — не дописывай рядом: отметь старое как отменённое, укажи
причину и ссылку на новое.

Внутри scope решаешь сам: разбиение модулей, структура кода, библиотеки
из technology.xml. Новая зависимость вне technology.xml — через спеку.

Остановись и спроси, если:
- спека допускает несколько толкований — назови варианты, не выбирай молча;
- данные противоречат спеке;
- меняется scope или появляется новое требование;
- предстоит необратимое: схема данных, публичный контракт, формат ответа API,
  удаление или перезапись артефактов .grace, переписывание истории git.

После каждой задачи критерии приёмки и verification из plan.xml должны пройти
до перехода к следующей. Не расширяй функционал без спеки.
```
