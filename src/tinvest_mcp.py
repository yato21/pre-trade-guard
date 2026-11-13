#!/usr/bin/env python3
"""
T-Invest MCP client — минимальный клиент для Streamable HTTP MCP.

Умеет: initialize -> tools/list -> tools/call, читает и JSON, и SSE-ответы.
Работает с prod и sandbox. Без токена сервер отдаёт 401.

Примеры:
  python3 tinvest_mcp.py list                      # список инструментов (нужен TINVEST_TOKEN)
  python3 tinvest_mcp.py list --sandbox            # то же для песочницы
  python3 tinvest_mcp.py call get_portfolio '{"accountId":"..."}'
  python3 tinvest_mcp.py list --url https://mcphive.ru/mcp   # любой MCP-сервер

Токен: ЛК Т-Инвестиций -> Настройки -> Токены API -> «Только чтение».
Кладём в переменную окружения TINVEST_TOKEN (или --token).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib3
import requests

PROD_URL = "https://invest-public-api.tbank.ru/mcp"
SANDBOX_URL = "https://sandbox-invest-public-api.tbank.ru/mcp"
PROTOCOL_VERSION = "2025-06-18"

# Бандл = системные CA + Russian Trusted Root CA (Минцифры).
# Без него *.tbank.ru в WSL отдаёт self signed certificate in certificate chain.
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE) if os.path.basename(_HERE) == "src" else _HERE
CA_BUNDLE = os.path.join(_ROOT, "certs", "ca-bundle.pem")


class MCPClient:
    def __init__(self, url: str, token: str | None = None, insecure: bool = False,
                 timeout: int = 60, verbose: bool = False):
        self.url = url
        self.token = token
        self.timeout = timeout
        self.verbose = verbose
        self.session_id: str | None = None
        self.protocol_version: str | None = None
        self._id = 0
        self.s = requests.Session()
        if insecure:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            self.s.verify = False
        elif os.path.exists(CA_BUNDLE):
            self.s.verify = CA_BUNDLE

    # --- низкий уровень -------------------------------------------------
    def _headers(self) -> dict:
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": self.protocol_version or PROTOCOL_VERSION,
        }
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    def _parse(self, resp: requests.Response):
        ctype = resp.headers.get("content-type", "")
        # SSE-серверы часто не указывают charset, и requests декодирует как latin-1
        raw_text = resp.content.decode("utf-8", errors="replace") if resp.content else ""
        if "text/event-stream" not in ctype:
            return json.loads(raw_text) if raw_text.strip() else {}
        # SSE. Часть серверов (включая каталог mcphive) кладёт в JSON-строки
        # настоящие переводы строк, поэтому payload может «разъезжаться» по
        # нескольким физическим строкам без префикса data:.
        # Стратегия: выкидываем служебные поля SSE, склеиваем остаток и
        # вытаскиваем первый корректный JSON-объект через raw_decode.
        kept = [l for l in raw_text.splitlines()
                if not l.startswith(("event:", "id:", "retry:", ":"))]
        # payload компактный: все переводы строк, оставшиеся после удаления
        # служебных полей, находятся ВНУТРИ JSON-строк => экранируем их.
        text = "\n".join(kept).replace("data:", "").replace("\n", "\\n")
        try:
            dec = json.JSONDecoder()
            start = text.find("{")
            if start != -1:
                msg, _ = dec.raw_decode(text[start:])
                if isinstance(msg, dict) and ("result" in msg or "error" in msg):
                    return msg
        except json.JSONDecodeError:
            pass
        raise RuntimeError(f"в SSE-ответе нет JSON-RPC сообщения: {resp.text[:300]}")

    def _post(self, payload: dict, expect_response: bool = True):
        resp = self.s.post(self.url, headers=self._headers(),
                           data=json.dumps(payload), timeout=self.timeout)
        if self.verbose:
            print(f"[{resp.status_code}] {resp.headers.get('content-type')}", file=sys.stderr)
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:500]}")
        sid = resp.headers.get("Mcp-Session-Id")
        if sid:
            self.session_id = sid
        if not expect_response:
            return None
        return self._parse(resp)

    def _rpc(self, method: str, params: dict | None = None):
        self._id += 1
        msg = self._post({"jsonrpc": "2.0", "id": self._id, "method": method,
                          "params": params or {}})
        if "error" in msg:
            raise RuntimeError(f"JSON-RPC error: {msg['error']}")
        return msg.get("result", {})

    # --- MCP ------------------------------------------------------------
    def initialize(self) -> dict:
        self._id += 1
        msg = self._post({
            "jsonrpc": "2.0", "id": self._id, "method": "initialize",
            "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                       "clientInfo": {"name": "tinvest-mcp-cli", "version": "1.0"}},
        })
        if "error" in msg:
            raise RuntimeError(f"initialize failed: {msg['error']}")
        result = msg.get("result", {})
        self.protocol_version = result.get("protocolVersion", PROTOCOL_VERSION)
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_response=False)
        return result

    def list_tools(self) -> list[dict]:
        tools, cursor = [], None
        while True:
            res = self._rpc("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(res.get("tools", []))
            cursor = res.get("nextCursor")
            if not cursor:
                return tools

    def call_tool(self, name: str, arguments: dict | None = None):
        return self._rpc("tools/call", {"name": name, "arguments": arguments or {}})


def main() -> int:
    ap = argparse.ArgumentParser(description="T-Invest MCP CLI")
    ap.add_argument("action", choices=["list", "call", "info"])
    ap.add_argument("args", nargs="*", help="для call: <tool_name> '<json_args>'")
    ap.add_argument("--url", default=None)
    ap.add_argument("--sandbox", action="store_true")
    ap.add_argument("--token", default=os.environ.get("TINVEST_TOKEN"))
    ap.add_argument("--insecure", action="store_true",
                    help="не проверять TLS (нужно из-за Russian Trusted Root CA)")
    ap.add_argument("--json", action="store_true", help="сырой JSON на выходе")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    url = a.url or (SANDBOX_URL if a.sandbox else PROD_URL)
    cli = MCPClient(url, a.token, insecure=a.insecure, verbose=a.verbose)

    try:
        init = cli.initialize()
        if a.action == "info":
            print(json.dumps(init, ensure_ascii=False, indent=2))
            return 0

        if a.action == "list":
            tools = cli.list_tools()
            if a.json:
                print(json.dumps(tools, ensure_ascii=False, indent=2))
                return 0
            print(f"{url}\nпротокол: {cli.protocol_version}  |  инструментов: {len(tools)}\n")
            for t in tools:
                schema = t.get("inputSchema", {}) or {}
                req = schema.get("required", []) or []
                props = list((schema.get("properties") or {}).keys())
                print(f"• {t.get('name')}")
                desc = (t.get("description") or "").strip().replace("\n", " ")
                if desc:
                    print(f"    {desc[:300]}")
                if props:
                    print(f"    params: {', '.join(props)}" + (f"  | required: {', '.join(req)}" if req else ""))
            return 0

        if a.action == "call":
            if not a.args:
                print("нужно: call <tool_name> ['<json>']", file=sys.stderr)
                return 2
            name = a.args[0]
            payload = json.loads(a.args[1]) if len(a.args) > 1 else {}
            print(json.dumps(cli.call_tool(name, payload), ensure_ascii=False, indent=2))
            return 0
    except Exception as e:  # noqa: BLE001
        print(f"ОШИБКА: {e}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
