# Подсказка перед заявкой: ненавязчивое раскрытие предупреждений в мобильном интерфейсе

**Статус:** исследование · **Дата фактов:** 29.11.2026 · **Владелец:** @yato21

Как встроить карточку последствий заявки в мобильный экран Т-Инвестиций, чтобы она помогала, но не мешала тем, кому не нужна. Сейчас это дашборд на
десяток блоков; цель — подсказка по запросу, которая в спокойном состоянии не занимает внимания. Источники первичные: Apple HIG, Material Design 3,
WCAG, справки брокеров, базовый стандарт Банка России, MiFID II и FCA, работы по привыканию к предупреждениям. Ссылки — на 29.11.2026.

## 1. Зачем это исследование

- Наш экран повторяет чужой поток: актив → счёт → тип → цена и количество → действие ([справка
  Т-Банка](https://www.tbank.ru/invest/help/brokerage/account/trade-on-bs/bids/)). Карточка последствий — единственное, что мы добавляем, и она
  рискует сломать сценарий.
- Инвариант продукта: только последствия, без рекомендаций ([brief.md](../brief.md)). Вопрос не «что написать», а «когда и как показать», чтобы текст
  не читался как реклама или отказ.
- Общий паттерн источников: платформы почти не блокируют сделку ради предупреждения, а дают информацию в момент, когда клиент уже сам решил смотреть.

## 2. Паттерны раскрытия

- **Progressive disclosure** — откладывать продвинутое и редкое на второй уровень, чтобы первый экран оставался простым ([NN/g,
  03.12.2006](https://www.nngroup.com/articles/progressive-disclosure/)); Apple: «Use progressive disclosure to make layouts cleaner and easier to
  interact with» ([HIG Layout](https://developer.apple.com/design/human-interface-guidelines/layout)). Спокойное состояние — норма, а не компромисс.
- **Disclosure-контрол** прячет детали до момента релевантности; подпись объясняет, что раскроется, и в одном представлении допустим только один такой
  контрол ([HIG Disclosure controls](https://developer.apple.com/design/human-interface-guidelines/disclosure-controls)). У нас — одна точка входа, а
  не шевроны по блокам.
- **Bottom sheet**: Material различает *standard* (обе области доступны одновременно) и *modal* (блокирует всё, пока не закроют) ([M3 Bottom
  sheets](https://m3.material.io/components/bottom-sheets/guidelines)); средний detent Apple советует прямо «to allow progressive disclosure of the
  sheet’s content» ([HIG Sheets](https://developer.apple.com/design/human-interface-guidelines/sheets)). Наша карточка — standard.
- **Snackbar против диалога.** Snackbar «shouldn't interrupt the user experience» и не требует взаимодействия; диалоги «purposefully interruptive, so
  they should be used sparingly» ([M3 Snackbar](https://m3.material.io/components/snackbar/guidelines), [M3
  Dialogs](https://m3.material.io/components/dialogs/guidelines)).
- **Alerts.** Apple: «Use alerts sparingly», «Avoid using an alert merely to provide information», «Avoid displaying alerts for common, undoable
  actions, even when they’re destructive» ([HIG Alerts](https://developer.apple.com/design/human-interface-guidelines/alerts)); модальность — только
  при «clear benefit» ([HIG Modality](https://developer.apple.com/design/human-interface-guidelines/modality)).

## 3. Практика брокеров

- **Trading 212** при редизайне называет «clearer inline warnings and messages before you review the order»: предупреждения живут внутри формы до
  проверки, а не в отдельном окне
  ([справка](https://helpcentre.trading212.com/hc/en-us/articles/39211011634077-The-Invest-order-screen-has-a-new-look)).
- **Robinhood**: подтверждение отдельным экраном, отправка свайпом, при auto-send «you'll bypass all order confirmations» ([фьючерсные
  заявки](https://robinhood.com/us/en/support/articles/futures-orders/)); **Webull** даёт выключить подтверждение — «orders will be submitted without
  an additional confirmation step» ([Webull Help](https://www.webull.com/help/faq/291-Order-Instructions-and-Settings)).
- **Interactive Brokers** держит предупреждения отдельной справочной страницей, а не внутри заявки ([Warnings and
  Disclosures](https://www.interactivebrokers.ie/en/general/homepage-disclosures.php)).
- **Т-Инвестиции**: инструкция описывает шесть типов заявок и шаги выставления, но предупреждений на экране заявки не документирует (справка Т-Банка
  выше). Числа показываются в момент решения, обязательность подтверждения отдана клиенту; маркетинговые обещания вендоров как факт не переносим.

## 4. Регуляторные рамки

- **MiFID II, ст. 24**: информация о затратах — «in good time», для дистанционных сделок допускается «without undue delay after the conclusion of the
  transaction»; там же требование понятности — «in a comprehensible form» ([ESMA, Article
  24](https://www.esma.europa.eu/publications-and-data/interactive-single-rulebook/mifid-ii/article-24-general-principles-and)). Ex-ante-раскрытие
  обязательно как режим, но не как модальное окно в каждой сделке.
- **FCA** не предписывает формулировки: «There is no requirement for mainstream investment promotions to include a separate risk warning», а
  behavioural testing показывает, что одна фраза «capital at risk» часто неэффективна ([FCA, обн.
  18.05.2026](https://www.fca.org.uk/firms/risk-warnings-mainstream-investments)).
- **Банк России**: декларации о рисках — до заключения договора и до определённых типов сделок, бесплатно доступны на сайте, факт предоставления
  хранится три года; о праве запретить использование активов напоминают не реже раза в год ([базовый
  стандарт](https://www.cbr.ru/Queries/UniDbQuery/File/90002/48), [пресс-релиз ЦБ, 30.12.2022](https://www.cbr.ru/press/event/?id=14455)).
- Вывод: закон не требует модального окна на каждую заявку — он требует, чтобы существенное раскрытие было доступно и зафиксировано. Форма
  определяется UX; фиксация факта показа нужна и для подсказки.

## 5. Усталость от предупреждений

- Классика: Benway, «Banner Blindness: The Irony of Attention Grabbing on the World Wide Web», Proceedings of the Human Factors and Ergonomics Society
  Annual Meeting, 10.1998 ([DOI](https://doi.org/10.1177/154193129804200504)); NN/g: люди игнорируют элементы, похожие на рекламу, — «banner blindness
  is an instance of learned behavior» ([NN/g, 22.04.2018](https://www.nngroup.com/articles/banner-blindness-old-and-new-findings/)).
- Привыкание переносится между предупреждениями: привыкание к частому неважному уведомлению снижает внимание и к редкому важному, эффект объясняется
  генерализацией, а не только усталостью ([Vance et al., SOUPS 2019](https://www.usenix.org/conference/soups2019/presentation/vance)). Одинаково
  выглядящие подсказки обесценивают друг друга.
- Лабораторно внимание падает в течение рабочей недели ([Vance et al., CHI 2017](https://scholarsarchive.byu.edu/facpub/9293); [Anderson et al., JMIS
  2016](https://doi.org/10.1080/07421222.2016.1243947)); в медицине усталость вызывают нерелевантные, повторяющиеся и плохо синхронизированные по
  времени алерты, а не только их количество ([Newton et al., JMIR 2026](https://pmc.ncbi.nlm.nih.gov/articles/PMC12919987/)).
- Выводы: частота подсказки ниже частоты заявок; показываем только релевантное этой заявке; разное по важности выглядит по-разному; «показать на
  всякий случай» обучает игнорировать.

## 6. Мобильные и доступностные ограничения

- Минимальная цель — 24×24 CSS px по WCAG 2.5.8 (AA), 44×44 — по 2.5.5 (AAA) ([W3C
  2.5.8](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)); Android рекомендует 48dp, причём область нажатия выходит за видимые
  границы ([Android Help](https://support.google.com/accessibility/android/answer/7101858)). Для нашей кнопки и чипа берём 48dp.
- Текст, появляющийся по hover/focus, должен быть dismissible, hoverable, persistent ([W3C
  1.4.13](https://www.w3.org/WAI/WCAG22/Understanding/content-on-hover-or-focus.html)); на телефоне это переносится на тап: подсказка не исчезает
  сама, пока её не закрыли.
- Перекрытие: modal bottom sheet по умолчанию не выше 50% экрана, Apple предупреждает не превращать модальный сценарий в «app within your app».
  Half-sheet сохраняет видимыми цену и количество.

## 7. Выводы для нашего случая

1. Спокойное состояние — стандартный экран заявки без новых блоков: подсказку не показываем, пока её не запросили (§2).
2. Точка входа одна: инлайн-строка или чип рядом с ценой и количеством, с подписью, что раскроется (§2).
3. Раскрытие — немодальный standard bottom sheet средней высоты, под ним видна форма с ценой и лотами (§2, §6).
4. Постоянно видимой остаётся одна строка-статус: severity-маркер в форме, которую клиент и так читает (§2, §3).
5. Модальный диалог — только там, где без ответа нельзя продолжить (например, не хватает ГО под маржинальную сделку §2).
6. Вид подсказки зависит от severity: нейтральная строка, чип или принудительное подтверждение. Одинаковый вид на разное по важности обучает
   игнорировать (§5).
7. Показываем только релевантное текущей заявке: нет неисполненной части, события или концентрации — блока нет вовсе. Нерелевантность, а не объём,
   главная причина усталости (§5).
8. Факт показа логируем как декларацию о рисках (ЦБ: три года, §4); цели — не меньше 48dp, закрытие явное (§6); «больше не показывать» — как в Webull
   и Robinhood (§3).

## 8. Источники

- Apple HIG: [sheets](https://developer.apple.com/design/human-interface-guidelines/sheets) ·
  [alerts](https://developer.apple.com/design/human-interface-guidelines/alerts) ·
  [disclosure-controls](https://developer.apple.com/design/human-interface-guidelines/disclosure-controls) ·
  [layout](https://developer.apple.com/design/human-interface-guidelines/layout) ·
  [modality](https://developer.apple.com/design/human-interface-guidelines/modality); Material 3: [bottom
  sheets](https://m3.material.io/components/bottom-sheets/guidelines) · [snackbar](https://m3.material.io/components/snackbar/guidelines) ·
  [dialogs](https://m3.material.io/components/dialogs/guidelines) (только JS-рендеринг)
- [NN/g, Progressive Disclosure, 03.12.2006](https://www.nngroup.com/articles/progressive-disclosure/) · [NN/g, Banner Blindness,
  22.04.2018](https://www.nngroup.com/articles/banner-blindness-old-and-new-findings/) · [Vance et al., SOUPS
  2019](https://www.usenix.org/conference/soups2019/presentation/vance) · [CHI 2017](https://scholarsarchive.byu.edu/facpub/9293) · [Anderson et al.,
  JMIS 2016](https://doi.org/10.1080/07421222.2016.1243947) · [Benway 1998](https://doi.org/10.1177/154193129804200504) · [Newton et al., JMIR
  2026](https://pmc.ncbi.nlm.nih.gov/articles/PMC12919987/)
- [ESMA, MiFID II ст. 24](https://www.esma.europa.eu/publications-and-data/interactive-single-rulebook/mifid-ii/article-24-general-principles-and) ·
  [FCA, обн. 18.05.2026](https://www.fca.org.uk/firms/risk-warnings-mainstream-investments) · [базовый стандарт
  ЦБ](https://www.cbr.ru/Queries/UniDbQuery/File/90002/48) · [пресс-релиз ЦБ, 30.12.2022](https://www.cbr.ru/press/event/?id=14455) · [WCAG
  2.5.8](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) · [WCAG
  1.4.13](https://www.w3.org/WAI/WCAG22/Understanding/content-on-hover-or-focus.html) · [Android touch
  target](https://support.google.com/accessibility/android/answer/7101858)
- Справки: [Т-Банк](https://www.tbank.ru/invest/help/brokerage/account/trade-on-bs/bids/) · [Trading
  212](https://helpcentre.trading212.com/hc/en-us/articles/39211011634077-The-Invest-order-screen-has-a-new-look) ·
  [Robinhood](https://robinhood.com/us/en/support/articles/futures-orders/) ·
  [Webull](https://www.webull.com/help/faq/291-Order-Instructions-and-Settings) ·
  [IBKR](https://www.interactivebrokers.ie/en/general/homepage-disclosures.php)

## 9. Что не удалось подтвердить

- **Практика брокеров подтверждена частично.** Есть Trading 212, Robinhood, Webull, IBKR. Справка Т-Банка предупреждений на экране заявки не
  описывает, скриншоты из этой сети недоступны — поведение приложения не проверено. Freedom Finance, Финам и eToro не собраны: страницы не отдались
  либо не описывают предтрейдовые предупреждения.
- **Отдельные цифры и перенос выводов.** Оценка «около 88% переопределений алертов за 10 лет» встречается как цитата в обзорах, первичную публикацию
  открыть не удалось. Данные по усталости — из медицины и информационной безопасности; прямых исследований на брокерских предупреждениях не найдено,
  перенос — аналогия, а не измеренный факт.
- **Влияние на завершение заявки и Material про progressive disclosure.** Ни Apple, ни Material не публикуют измеримого эффекта подсказок на task
  completion; отдельного раздела Material о progressive disclosure найти не удалось (страницы foundations доступны только через JS).
- **Не проверено на живом приложении:** визуальные размеры, поведение листов и реальные тексты предупреждений у Т-Инвестиций. До вёрстки это нужно
  сверить вручную.
