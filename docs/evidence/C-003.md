# C-003 GUARD-HARDENING — доказательства

Дата: 17.11.2026. Изменение: [C-003-GUARD-HARDENING](../../.grace/changes/active/C-003-GUARD-HARDENING/spec.xml).

## Что закрыто

| Дыра аудита | Исправление | Доказательство |
|---|---|---|
| Лимит 80 показывал VWAP 87.7 и 100% покрытия | `walk_the_book` принимает `limit_price` и не берёт уровни за пределом; остаток не экстраполируется | `backend/tests/test_walk_the_book.py`, живой `/check` |
| Лимит 1000 выше `limitUp` доходил до карточки | Общая `validate_limit_price` на `/check` и `/orders` | `backend/tests/test_price.py`, `backend/tests/test_api.py` |
| `QUAL_STATUS_UNQUALIFIED` и пустой профиль давали 200 | Явный unqualified — стоп; отсутствие профиля и категорий — стоп; boolean `false` песочницы использует `qualifiedForWorkWith` | `test_account_snapshot.py`, `test_service.py` |
| Пустой стакан / счёт давали голый 500 | `AccountMissing`, `McpDown`, `ValidationFailed` и fallback `INTERNAL` в конверте | `test_api.py`, `test_service.py` |
| Повтор после ошибки отправки не отправлял | `retry` повторяет упавшее действие; ключ один на проверенную заявку | `useCheckFlow.test.ts`, `test_order_service.py` |
| Одно тело с тем же ключом возвращало чужой ответ | fingerprint тела в `OrderSender`, 409 при расхождении | `test_order_service.py` |
| Поздний `/check` помечал изменённую форму checked | token проверки и инвалидация при `setField` | `useCheckFlow.test.ts` |
| «Применить» активна во время проверки | `applying` передан из `App`, hook блокирует повторный запуск | `App.test.tsx`, `CheckCard.test.tsx` |
| Нет цены лимита и фиктивное исполнение | Шапка показывает предел и расстояние; при `filledLots=0` вместо VWAP — «сейчас не исполнится» | `CheckCard.test.tsx`, живой браузер |
| «Достаточность, %» и сырые enum | Подпись `×`, русские статусы заявки и eligibility, склонение лотов | `CheckCard.test.tsx`, `App.test.tsx` |

## Живой `/check` RNFT

После перезапуска backend с актуальным кодом, счёт из `invest_list_accounts`:

| Цена | Ответ | Поля исполнения |
|---|---|---|
| 80 | 200 | filledLots=0, coverage=0, warning «Немедленного исполнения нет» |
| 87.65 | 200 | filledLots=10, coverage=1, VWAP по уровням не выше 87.65 |
| 87.70 | 200 | filledLots=10, VWAP 87.65 — уровни 87.70 не берутся |
| 1000 | 422 | `PRICE_OUT_OF_BOUNDS`, «выше верхней границы коридора 98.2» |
| 0 | 422 | `PRICE_OUT_OF_BOUNDS`, «должна быть положительной» |
| 87.655 | 422 | `PRICE_OUT_OF_BOUNDS`, «не кратна шагу цены 0.01» |

Браузерный сценарий на `:5179` показал для лимита 80: заголовок «Предел 80 ₽», «−8.73% к середине»,
блок «Сейчас не исполнится», покрытие 0%; для цены 1000 — сообщение «Не удалось. Цена 1000 выше
верхней границы коридора 98.2» без сырого кода, кнопка отправки disabled.

Особенность живых данных: песочница T-Invest отдаёт `qualStatus: false` (boolean), а не
`QUAL_STATUS_UNQUALIFIED`; разрешённые классы приходят в `qualifiedForWorkWith`. Явный строковый
`QUAL_STATUS_UNQUALIFIED` по-прежнему запрещает сделку, отсутствующий профиль без категорий — тоже.
Это зафиксировано в `design-context.xml`.

## Гейты

```text
cd backend && pytest -q
174 passed in 1.70s

cd frontend && npx vitest run
8 files, 60 tests passed

cd frontend && npm run build
tsc -b && vite build — успешно

python3 scripts/check_no_advice.py
Рекомендательных формулировок нет: проверено 2 каталога.

grace lint --path . --assertions current
Errors: 0
```

Живой `/orders` в этом изменении не создавал новую заявку: проверка отправки покрыта unit/API-тестами
с fake MCP; C-002 живая заявка остаётся в силе.

```text
grace lint --path . --change C-003-GUARD-HARDENING --assertions target --run-commands
4/4 commands passed; Errors: 0

grace lint --path . --change C-003-GUARD-HARDENING --assertions final --run-commands
4/4 commands passed; Errors: 0
```
