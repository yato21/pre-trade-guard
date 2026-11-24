# Настройка машины

Три вещи, без которых проект не запускается: сертификаты, токен песочницы, CLI GRACE. Файл `certs/ca-bundle.pem` и `.env` в git не попадают — их собирает каждый у себя.

## 1. Сертификаты

Домен `*.tbank.ru` подписан **Russian Trusted Root CA (Минцифры)**, а не GlobalSign. Без корневого сертификата клиент падает с `self signed certificate in certificate chain`.

```bash
mkdir -p certs

# системные корни
cp /etc/ssl/certs/ca-certificates.crt certs/ca-bundle.pem

# корень Минцифры: https://www.gosuslugi.ru/crt (файл .cer, внутри PEM)
# если пришёл в DER — конвертировать:
#   openssl x509 -inform DER -in russian_trusted_root_ca.cer -out ru-root.pem
cat russian_trusted_root_ca.cer >> certs/ca-bundle.pem
```

В репозитории лежит `certs/russian_trusted_root_ca.cer` (PEM, один сертификат) — его можно взять оттуда, если он у вас есть; в git он не коммитится.

Проверка:

```bash
curl --cacert certs/ca-bundle.pem -s -o /dev/null -w "%{http_code}\n" \
  https://sandbox-invest-public-api.tbank.ru/mcp
```

Ожидаемо: любой HTTP-код вместо ошибки TLS.

## 2. Токен

```bash
cp .env.example .env
# вписать SANDBOX_TOKEN из ЛК Т-Инвестиций: Настройки → Токены API → Sandbox
```

Токен показывается один раз, живёт 3 месяца с последнего использования, применить надо в первые 7 дней. Sandbox-токен отдельный: на обычных методах вернёт ошибку.

## 3. Клиент MCP

```bash
set -a && . ./.env && set +a && export TINVEST_TOKEN="$SANDBOX_TOKEN"

python3 src/tinvest_mcp.py info --sandbox    # protocolVersion 2025-06-18, сервер 1.51.2
python3 src/tinvest_mcp.py list --sandbox    # 68 инструментов
python3 src/tinvest_mcp.py call invest_get_orderbook \
  '{"instrumentId":"SBER_TQBR","depth":10}' --sandbox
```

## 4. CLI GRACE

```bash
bun add -g @osovv/grace-cli
grace --version    # 4.2.1, должна совпадать с версией набора скиллов
grace status --path .
```

Без CLI скиллы `grace-status` и `grace-cli` нерабочие, а гейты `lint --assertions baseline|target|final` вырождаются в ручную сверку XML.

## 5. Проверка, что всё сошлось

```bash
git status                 # рабочее дерево чистое
grace status --path .      # Project Kind: none (до grace-init) или grace4
python3 src/tinvest_mcp.py info --sandbox | head -3
```
