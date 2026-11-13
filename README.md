# Pre-trade guard — T-Invest «Инвест. Премаркет»

Проверка заявки до отправки на биржу: экран показывает последствия сделки в цифрах (проскальзывание по стакану, доля в портфеле, запас под ГО, комиссии и события) и предлагает варианты исполнения.

Номинация: AI-агент. Этап: SYSTEM BUILD (23.11–03.12), демо 05.12.

## Структура

```
docs/
  application.md         постановка: идея, сценарий, API-совместимость, риски
  hackathon-and-api.md   программа, MCP, грабли, лимиты API
src/
  tinvest_mcp.py         CLI к T-Invest MCP: list / call / info
scripts/
  fetch.sh               выгрузка страницы в текст
  gen_tools_md.py        пересборка описания инструментов MCP
reference/
  mcp/                   список 68 инструментов, документация, лимиты, токены
  github/pretrade/       обзор open-source библиотек под MVP
certs/                   бандл сертификатов (вне git)
```

## Быстрый старт

```bash
set -a && . ./.env && set +a && export TINVEST_TOKEN="$SANDBOX_TOKEN"

python3 src/tinvest_mcp.py info --sandbox          # handshake, версия сервера
python3 src/tinvest_mcp.py list --sandbox          # 68 инструментов
python3 src/tinvest_mcp.py call invest_get_orderbook '{"instrumentId":"SBER_TQBR","depth":10}' --sandbox
```

Требуется `certs/ca-bundle.pem` (системные CA + Russian Trusted Root CA). Файл вне git: на новой машине собрать заново из `certs/russian_trusted_root_ca.cer`.

## GRACE

В `.dsh/skills/` установлены 15 скиллов методологии GRACE 4 (contract-first разработка с `.grace`-артефактами) из [osovv/grace-marketplace](https://github.com/osovv/grace-marketplace). Старт нового проекта — `grace-init`, дальше `grace-spec` → `grace-plan` → `grace-execute`.

Опциональная CLI (lint, status, навигация по графу): `bun add -g @osovv/grace-cli`, затем `grace lint --path . --assertions current`.

## Статус

- [x] Заявка SIGNAL IN отправлена
- [ ] CONTEXT LOADED 21.11
- [ ] Каркас: MCP-шлюз с кэшем
- [ ] Флаги: проскальзывание, концентрация, ГО, комиссии
- [ ] Экран проверки заявки
- [ ] Скоринг риска на свечах
- [ ] Демо-сценарии и репетиция
