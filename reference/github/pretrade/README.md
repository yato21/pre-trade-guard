# GitHub-репозитории под MVP «pre-trade guard» — шорт-лист

Дата снятия данных: **02.11.2026**. Продукт: экран проверки заявки до отправки на биржу (T-Invest), 4 флага:
ликвидность стакана → концентрация → маржа/ГО → затраты и события. Стек MVP: Python + React, 11 дней, 4 человека.

## Метод и оговорки

- Звёзды — `stargazerCount` с HTML-страницы репозитория; лицензия — `spdxId` из той же страницы,
  сверено с `GET /repos/{owner}/{repo}` (unauthenticated).
- Дата последнего коммита — atom-фид `github.com/{repo}/commits/{default_branch}.atom` (реальный коммит),
  а не `pushed_at` из API: у `pushed_at` бывают ложные «свежие» даты из-за dependabot-ветвей
  (пример: `edge-trader` — `pushed_at` 2026-11-02, последний коммит в `main` 2026-10-29).
- Содержание («что делает / что перенять») проверено по README и исходникам через `raw.githubusercontent.com`,
  пути к файлам указаны там, где код реально лежит.
- Лимиты неавторизованного GitHub: search 10 запросов/мин, core 60/час — работал с паузами, поэтому
  глубокий обход «по звёздам» не делался: часть кандидатов отсеяна по названию/описанию без fetch.
- Всё, что не удалось загрузить, помечено явно. Ничего не додумано: если фичи нет в README/коде — её нет в таблице.

## Таблица: 15 репозиториев

| # | Напр. | owner/repo | ★ | Посл. коммит | Лицензия | Язык |
|---|-------|-----------|---|--------------|----------|------|
| 1 | A | [openpitkit/pit](https://github.com/openpitkit/pit) | 4 | 2026-11-01 | Apache-2.0 | Rust (+Py/Go/JS/C++) |
| 2 | A | [vnpy/vnpy_riskmanager](https://github.com/vnpy/vnpy_riskmanager) | 24 | 2026-10-05 | MIT | Python |
| 3 | A/C | [quantconnect/Lean](https://github.com/quantconnect/Lean) | 22 343 | 2026-10-30 | Apache-2.0 | C# |
| 4 | A/B/E | [SarmadSufyan/Smart-Order-Routing-ApnaExchange](https://github.com/SarmadSufyan/Smart-Order-Routing-ApnaExchange) | 2 | 2026-10-26 | MIT | Python + React |
| 5 | B | [nkaz001/hftbacktest](https://github.com/nkaz001/hftbacktest) | 5 034 | 2025-12-23 | MIT | Rust (+Python) |
| 6 | B | [bmoscon/orderbook](https://github.com/bmoscon/orderbook) | 321 | 2026-10-31 | GPL-3.0 | Python/C |
| 7 | B | [joshuapjacob/almgren-chriss-optimal-execution](https://github.com/joshuapjacob/almgren-chriss-optimal-execution) | 49 | 2022-02-02 | MIT | Python (Jupyter) |
| 8 | C | [dcajasn/Riskfolio-Lib](https://github.com/dcajasn/Riskfolio-Lib) | 4 581 | 2026-10-30 | BSD-3-Clause | Python (C++ ext) |
| 9 | C | [skfolio/skfolio](https://github.com/skfolio/skfolio) | 2 578 | 2026-10-29 | BSD-3-Clause | Python |
| 10 | C | [robertmartin8/PyPortfolioOpt](https://github.com/robertmartin8/PyPortfolioOpt) | 6 140 | 2026-07-07 | MIT | Python |
| 11 | C | [ranaroussi/quantstats](https://github.com/ranaroussi/quantstats) | 7 777 | 2026-09-27 | Apache-2.0 | Python |
| 12 | D | [stefan-jansen/machine-learning-for-trading](https://github.com/stefan-jansen/machine-learning-for-trading) | 21 673 | 2026-10-29 | MIT | Python (Jupyter) |
| 13 | D | [mchiuminatto/triple_barrier](https://github.com/mchiuminatto/triple_barrier) | 14 | 2026-09-29 | MIT | Python |
| 14 | E | [simonro/edge-trader-for-schwab](https://github.com/simonro/edge-trader-for-schwab) | 57 | 2026-10-29 | MIT | Python + HTML/JS |
| 15 | E | [tradingview/lightweight-charts](https://github.com/tradingview/lightweight-charts) | 17 748 | 2026-10-22 | Apache-2.0 | TypeScript |

## Что делает и что конкретно перенять

### A. Pre-trade risk / order validation

**1. openpitkit/pit** — embeddable pre-trade risk engine: детерминированный in-memory пайплайн,
который до отправки на площадку принимает/отклоняет заявку и резервирует состояние
(`Spot Funds`, `Order Validation`, `Rate Limit`, `Order Size Limit`, `P&L Kill Switch`, `Account Blocking`, `Drop Copy`).
Python-пакет ставится из PyPI (`pip install openpit`).
**Перенять:** сам контракт «вердикт вместо bool» — `execute_pre_trade(order) -> Ok(reservation) | Err(rejects)`,
где rejects — список причин с кодами; плюс таксономию политик (`OrderSizeLimit{max_quantity, max_notional}`)
и идею «политика читает market data, чтобы оценить заявку в деньгах».
Смотреть: `README.md`, `bindings/python/docs/guides/policies.md`, `bindings/js/src/policy/*.rs`.
Ограничение: 4★, pre-1.0 (minor-версии ломают API) — брать как образец интерфейса, не как зависимость.

**2. vnpy/vnpy_riskmanager** — «事前风控» (pre-trade) модуль VeighNa: набор правил, каждое проверяется
на каждом `OrderRequest`. Готовые правила: `ActiveOrderRule` (лимит активных заявок), `DailyLimitRule`
(заявки/отмены за день), `DuplicateOrderRule` (дубли в коротком окне), `OrderSizeRule` (объём и стоимость),
`OrderValidityRule` (существование контракта, кратность шагу цены, лимит биржи по лоту).
**Перенять:** архитектуру «правило = класс с `parameters: dict[str, str]` + `on_init()` + `check_allowed(req, gateway) -> bool`»
и загрузку правил из папки с настройками из JSON (`engine.py`: отдельные списки tick/order/trade/timer-правил) —
это ровно то, что нужно для конфигурируемых флагов и для UI настроек (`ui/widget.py` — таблица параметров).
Смотреть: `vnpy_riskmanager/template.py`, `engine.py`, `rules/order_size_rule.py`.
MIT, чистый Python (Cython-версии опциональны), можно копировать код правил почти дословно.

**3. quantconnect/Lean** — большой C#-движок, но в нём самая аккуратная из открытых реализаций
*маржинальной* проверки заявки. Не интегрировать, читать как эталон.
**Перенять:** `BuyingPowerModel.HasSufficientBuyingPowerForOrder(...)` → результат с причиной,
`GetMarginRemaining(portfolio, security, direction)` — свободная маржа под направление сделки,
`GetMaximumOrderQuantityForTargetBuyingPower(...)` — «какой максимальный размер влезает» (это и есть
альтернативное исполнение «уменьшить объём»), `SecurityMarginModel` — initial/maintenance requirement,
`IFeeModel` — комиссии отдельным объектом, а не константой.
Смотреть: `Common/Securities/BuyingPowerModel.cs`, `Common/Securities/SecurityMarginModel.cs`, `Common/Orders/Fees/`.
Важно: `IRiskManagementModel` в Lean — пост-фактум (управление открытой позицией), не pre-trade; не путать.

**4. SarmadSufyan/Smart-Order-Routing-ApnaExchange** — студенческий, но по форме почти наш продукт:
SOR по крипто-биржам с локальными стаканами, 7 детерминированных pre-trade проверок в одной чистой функции,
риск-монитор, kill switch, TWAP/VWAP/POV/iceberg/IS (Almgren–Chriss), React-страница риск-менеджера, аудит-лог.
**Перенять:** порядок проверок и их разбиение — `kill_switch → size_limit → order_notional → rate_limit →
position_limit → notional_limit → symbol_restriction`, чистую функцию `evaluate_order(OrderSpec, RiskContext)`
(легко тестировать и переиспользовать в batch/стресс-прогоне), модель `RiskCheckDetail` для аудита
и `frontend/src/pages/RiskManager.tsx` как каркас экрана с лимитами.
Плюс `services/execution` — «идти по стакану с учётом комиссий» и оценка исполнения.
Смотреть: `backend/services/risk_engine/`, `frontend/src/pages/RiskManager.tsx`. MIT, Python + React — самый дешёвый
источник структуры «risk engine + UI» за 11 дней. Оговорка: 2★, студенческий проект, код читать критически.

### B. Проскальзывание и ликвидность стакана

**5. nkaz001/hftbacktest** — тик-в-тик реплей L2/L3 с учётом задержек фида и заявки и **позиции в очереди**
при симуляции исполнения. Это единственный из найденных, кто честно моделирует «а я бы вообще исполнился?».
**Перенять:** модель заполнения по уровню (сколько объёма реально снимется при данной задержке) и формулы
комиссий; для MVP полезнее как калибровка наивной оценки «идём по стакану», а не как зависимость.
Смотреть: README + tutorials на readthedocs (Impact of Order Latency, Queue-Based Market Making). MIT.
Тяжёл для 11 дней — только как справочник допущений.

**6. bmoscon/orderbook** — быстрый L2/L3 стакан (C внутри, Python-обёртка), numpy-массивы, контрольные суммы.
**Перенять:** структуру данных локального стакана (bid/ask массивы уровней + mid) — либо использовать напрямую,
либо переписать 60 строк на numpy. **Лицензия GPL-3.0** — для закрытого продукта копировать код нельзя,
только идею структуры; в MVP достаточно `sortedcontainers`/numpy.

**7. joshuapjacob/almgren-chriss-optimal-execution** — солвер оптимальной траектории исполнения (AC-модель).
**Перенять:** кривую «издержки vs время» — из неё получается честный текст альтернативы:
«маркет на 100% сейчас ≈ X% проскальзывания; разбить на 5 частей за 20 мин ≈ 0.4X% + риск движения».
MIT, ноутбук, читается за час; коммит 2022 — код не обновляется, для справки достаточно.

### C. Портфельный риск, концентрация

**8. dcajasn/Riskfolio-Lib** — 26 выпуклых мер риска (CVaR, CDaR, EDaR, средняя/максимальная просадка),
оптимизация с ограничениями, графики. **Перенять:** готовые функции мер риска «портфель до / после сделки»
и `Constraints` — быстрее, чем писать CDaR самому; для флага концентрации хватает доли веса, но для
«во что превращается риск» библиотека даёт числа сразу.
Смотреть: README, `riskfolio/src/`. BSD-3, активна. Тяжелее skfolio по API, зато мер риска больше.

**9. skfolio/skfolio** — sklearn-подобный API (`fit/predict`), `Portfolio`, меры риска и **готовые ограничения**:
weight / group / budget / turnover / cardinality, Max Diversification, ratio measures, стресс-тесты.
**Перенять:** `Group Constraints` — это буквально «доля сектора ≤ X%», а `cardinality` — «не больше N бумаг»;
плюс `RatioMeasure` для сравнения «портфель сейчас / после сделки». BSD-3, коммиты свежие (2026-10-29),
ставится `pip install skfolio`, зависимость от sklearn уже привычна команде. Мой выбор №1 для флага концентрации.

**10. robertmartin8/PyPortfolioOpt** — классика: эффективная граница, `efficient_risk(target_volatility)`,
`add_constraint` / `add_objective` / **`add_sector_constraints(sector_mapper, sector_lower, sector_upper)`**,
и главное — `DiscreteAllocation` (округление весов в целые лоты под цену и бюджет).
**Перенять:** `add_sector_constraints` (секторный лимит в 3 строки) и `DiscreteAllocation` — «сколько лотов
влезает в целевой вес» = готовый блок «альтернативный размер заявки». MIT. Репозиторий живой, но релизы реже
(последний коммит 2026-07-07) — для MVP не проблема.

**11. ranaroussi/quantstats** — метрики доходности/риска и HTML-тиршиты.
**Перенять:** только формулы метрик (Sharpe, Sortino, max DD, VaR) для карточки «портфель после сделки»;
готового *концентрационного* скоринга там нет (ни HHI, ни sector exposure) — это надо писать самим (10 строк).
Apache-2.0. В MVP полезна, если нужен отчёт-тиршит для демо.

### D. Скоринг неблагоприятного движения (свечи, минуты–дни)

**12. stefan-jansen/machine-learning-for-trading** — код книги ML4T, скрипты рядом с ноутбуками.
**Перенять:** `07_defining_the_learning_task/04_maximum_favorable_adverse_excursion.py` — расчёт MFE/MAE
(насколько цена ушла против позиции до горизонта) и `03_label_methods.py` — разметка «плохая сделка»
по барьерам. Это ровно целевая переменная для флага «неблагоприятное движение», воспроизводимо, без HFT.
Плюс `06_strategy_definition/02_cv_foundations.py` — как валидировать без утечек (purged CV).
MIT, 21.7k★, но репозиторий огромный: копировать 2 файла, не клонировать в прод.

**13. mchiuminatto/triple_barrier** — маленький (pandas/numpy) лейблер тройного барьера: для каждой сделки
пишет, когда и почему закрылась (stop / take / expiry), умеет строить график события.
**Перенять:** функцию разметки «сделка стала плохой за N минут» и таблицу исходов — прямо в офлайн-валидацию
precision флагов (метрика из §8 заявки). MIT, 14★, автор честно пишет «не тестировано в реальной торговле» —
использовать как код, не как истину.

### E. UI/UX проверки заявки

**14. simonro/edge-trader-for-schwab** — локальный дашборд + **one-click order ticket** для Schwab:
размер позиции считается от суммы в долларах, которую готов потерять; брекет-ордер, R-линейка, P&L из
собственных филов, «неполные данные помечаем как неполные». MIT, один Python-процесс + один HTML.
**Перенять:** UX тикета (риск → размер → стоп/тейк → подтверждение), принцип «честные числа» (не показывать
приблизительную оценку как точную), структуру `companion/trading.py` + `orders.py` + `bracket.py`
и разметку `companion/static/index.html` (одна страница, без сборки — быстро для демо).
Смотреть также ветки `options-ticket`, `ticket-limit-price` — там эволюция тикета.

**15. tradingview/lightweight-charts** — компактная canvas-графика (по бандл-бейджу — десятки КБ, без зависимостей).
**Перенять:** график цены с наложением «ожидаемая средняя цена исполнения» и «зона проскальзывания»
(две линии/заливка между mid и VWAP исполнения) — визуально объясняет флаг №1 лучше текста.
Apache-2.0, ставится за минуты в React.

## Топ-5, которые реально ускоряют MVP

| Проект | Что даёт готового | Экономия |
|---|---|---|
| **skfolio** | group/weight-ограничения, меры риска, ratio measures | 1–1.5 дня на флаг концентрации |
| **vnpy_riskmanager** | 5 готовых правил + движок правил + UI параметров | 1 день на «policy layer» |
| **PyPortfolioOpt** | `add_sector_constraints`, `DiscreteAllocation`, `efficient_risk` | 0.5–1 день на «альтернативный размер» |
| **SarmadSufyan/ApnaSOR** | порядок 7 проверок, `evaluate_order`, React-страница риск-лимитов, book-walk с комиссиями | 1 день на каркас «engine + экран» |
| **edge-trader-for-schwab** | рабочий order ticket (риск → размер → подтверждение) на Python+HTML | 0.5–1 день на UX тикета |

Плюс `lightweight-charts` (2–3 часа на график с зоной проскальзывания) и скрипт MFE/MAE из ML4T
(2–3 часа на разметку для проверки precision).

## Что НЕ брать

| Проект | Почему |
|---|---|
| [nautechsystems/nautilus_trader](https://github.com/nautechsystems/nautilus_trader) (31 157★, 2026-11-02) | **LGPL-3.0** + своя архитектура event-driven трейдера: чтобы встроить, надо жить внутри неё. За 11 дней — нет. |
| [hudson-and-thames/mlfinlab](https://github.com/hudson-and-thames/mlfinlab) (4 964★, коммит 2021-12-01) | Лицензия `NOASSERTION` — фактически коммерческая/ограниченная; плюс репозиторий не обновляется с 2021. Triple-barrier берём из MIT-репозиториев выше. |
| [quantopian/empyrical](https://github.com/quantopian/empyrical) (1 518★, последний коммит 2020-10-14) | Мёртв 6 лет; метрики есть в quantstats/pyfolio-reloaded. |
| [OpenBB-finance/OpenBB](https://github.com/OpenBB-finance/OpenBB) (75 014★, 2026-11-02) | `NOASSERTION` (AGPL-семейство) + платформа терминала: тянет свою оболочку, заявку не проверяет. |
| [hummingbot/hummingbot](https://github.com/hummingbot/hummingbot) (20 909★) / [freqtrade](https://github.com/freqtrade/freqtrade) (56 309★, GPL-3.0) | Боты с собственной инфраструктурой и GPL; для «проверить одну заявку» — оверкилл, лицензия заразна. |
| [bmoscon/orderbook](https://github.com/bmoscon/orderbook) (321★) | Не «не брать», а **не копировать код**: GPL-3.0. Только идея структуры. |
| [SarmadSufyan/ApnaSOR](https://github.com/SarmadSufyan/Smart-Order-Routing-ApnaExchange), [openpitkit/pit](https://github.com/openpitkit/pit) | Молодые (2★/4★), API нестабилен (pit pre-1.0). Брать структуру и правила, не как зависимость. |

## Маппинг на 4 флага MVP

| Флаг | Откуда взять |
|---|---|
| Ликвидность стакана / проскальзывание | своя функция «идём по стакану» (идея из ApnaSOR `services/execution`, допущения — из hftbacktest), визуализация — lightweight-charts |
| Концентрация после сделки | skfolio (group/weight constraints) + PyPortfolioOpt `add_sector_constraints`; HHI и sector share — 10 строк сами |
| Маржа / ГО | Lean `BuyingPowerModel` (структура: free margin → required margin → max qty), T-Invest `GetMargins` как источник чисел |
| Затраты / события | Lean `IFeeModel` (комиссии объектом), ApnaSOR `order_notional`/fees в book-walk, пороги по НКД/дивидендам — свои правила в стиле vnpy |
| Скоринг неблагоприятного движения | MFE/MAE из ML4T + triple-barrier разметка, проверка precision на истории SBER |

## Ограничения этого обзора

- Полного перебора GitHub не было: поиск по `in:name,description` в неавторизованном режиме отдаёт
  шумные результаты и лимит 10/мин, поэтому список собран из «известные + проверенные точечным fetch».
  Репозиториев с формулировкой «pre-trade risk» на GitHub мало и почти все — 0–5★ (см. ниже), так что
  практическая ценность в них низкая: рынок закрыт, а то, что открыто, — учебные проекты.
- Найденные, но не включённые (0–2★, без лицензии или однофайловые): `policygate/policygate-capital`
  (ALLOW/DENY/MODIFY, без лицензии), `angrynor/preflight-check` (TS, без лицензии), `MrKhan025/PreTrade`
  (Streamlit-опционы), `yunjialiu1235-lgtm/risklens`, `AdamTran2008/RiskLens`, `thomashart17/pre-trade-risk-gateway`
  (FPGA), `rz74/FPGA-Pre-Trade-Risk-and-Order-Gateway` (Verilog). Все — либо не про наш сценарий,
  либо без лицензии.
