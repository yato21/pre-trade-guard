#!/usr/bin/env python3
"""Замер метрик экрана заявки: воспроизводит таблицу из docs/evidence/C-023.md.

Зачем: доказательство изменения C-023 ссылается на числа (шапка до листа 230, поле 948×56,
степпер 44×44, юнит 60×56, панель 400). Скрипт снимает их с живого приложения одним разбором
DOM, поэтому числа можно перепроверить из клона, а не верить скриншоту.

Что нужно:
  - запущенный dev-сервер фронтенда: `cd frontend && npm run dev`;
  - chromium в PATH (headless);
  - заполненная форма не требуется: меряются пустые поля и кнопка.

Запуск:
  python3 scripts/measure_frontend_metrics.py                  # 980 px, отчёт
  python3 scripts/measure_frontend_metrics.py --width 390
  python3 scripts/measure_frontend_metrics.py --width 1024 --open-sheet
  python3 scripts/measure_frontend_metrics.py --limit           # лимитная заявка: поле цены 12 от края
  python3 scripts/measure_frontend_metrics.py --check          # падать при расхождении

Ожидания взяты из спеки C-023 и дампа их страницы (`.backups/order-screen-dom`, локальный):
поле 56 в высоту с радиусом 16, фон rgba(36,74,127,.06), шаг 44×44 радиус 12, юнит 60×56,
кнопка 56 с радиусом 16, отступы листа 16, шапка до листа 230 (±4) от 600 px.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "frontend" / "index.html"

PROBE = """
<script>
(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const params = new URLSearchParams(location.hash.slice(1));
  // Ждём, пока приложение отрисуется: скрипт стоит в конце body, а React монтируется после.
  for (let i = 0; i < 80; i += 1) {
    if (document.querySelector("header") && document.querySelector('[aria-label="Количество"]')) break;
    await wait(100);
  }
  await wait(300);
  const open = params.get("open");
  if (open) {
    for (let i = 0; i < 60; i += 1) {
      const combo = [...document.querySelectorAll('[role="combobox"]')].find(
        (node) => node.getAttribute("aria-label") === open,
      );
      const button = combo || [...document.querySelectorAll("button")].find(
        (node) => node.textContent.trim() === open,
      );
      if (button) { button.click(); break; }
      await wait(100);
    }
    await wait(500);
  }
  // pick выбирает значение в открытом списке: так проверяется поле цены у лимитной заявки.
  const pick = params.get("pick");
  if (pick) {
    for (let i = 0; i < 60; i += 1) {
      const option = [...document.querySelectorAll('[role="option"]')].find(
        (node) => node.textContent.trim().startsWith(pick),
      );
      if (option) { option.click(); break; }
      await wait(100);
    }
    await wait(500);
  }
  const box = (selector) => {
    const node = typeof selector === "string" ? document.querySelector(selector) : selector;
    if (!node) return null;
    const rect = node.getBoundingClientRect();
    const style = getComputedStyle(node);
    return {
      w: Math.round(rect.width), h: Math.round(rect.height), x: Math.round(rect.x), y: Math.round(rect.y),
      radius: style.borderTopLeftRadius, bg: style.backgroundColor, font: style.fontSize,
    };
  };
  const sheet = document.querySelector("main");
  const quantity = document.querySelector('[aria-label="Количество"]');
  const fieldBox = quantity ? quantity.parentElement : null;
  const plus = document.querySelector('[aria-label="Больше"]');
  const metrics = {
    header: box("header"),
    sheet: box(sheet),
    back: box('[aria-label="Назад"]'),
    account: box('[role="combobox"][aria-label="Счёт"]'),
    typeChip: box('[role="combobox"][aria-label="Тип заявки"]'),
    direction: box('[role="group"][aria-label="Направление"]'),
    quantityField: box(quantity ? quantity.parentElement : null),
    stepper: box('[aria-label="Меньше"]'),
    unit: box('[data-testid="quantity-unit"]'),
    pill: box('[data-testid="notional-pill"]'),
    live: box('[data-testid="live-hint"]'),
    quantityFieldPadRight: fieldBox ? Math.round(parseFloat(getComputedStyle(fieldBox).paddingRight)) : null,
    stepperGapRight:
      fieldBox && plus
        ? Math.round(fieldBox.getBoundingClientRect().right - plus.getBoundingClientRect().right)
        : null,
    priceFieldPadLeft: (() => {
      const price = document.querySelector('[aria-label="Купить не дороже"]');
      if (!price || !price.parentElement) return null;
      return Math.round(parseFloat(getComputedStyle(price.parentElement).paddingLeft));
    })(),
    cta: box('[data-testid="order-cta"]'),
    sheetPanel: box('[role="dialog"]'),
    listbox: box('[role="listbox"]'),
  };
  metrics.viewport = { w: Math.round(window.innerWidth), h: Math.round(window.innerHeight) };
  const pre = document.createElement("pre");
  pre.id = "metrics";
  pre.textContent = JSON.stringify(metrics);
  document.body.appendChild(pre);
})();
</script>
"""


def expected(width: int) -> dict:
    """Ожидания, зависящие от ширины окна (отступы листа 16 с каждой стороны).

    Ширину берём из window.innerWidth, а не из --window-size: chromium подрезает
    узкие окна, и при --width 390 страница верстается на 500 px.
    """
    field = width - 32
    wide = width >= 600
    return {
        "sheet.y": (230, 4) if wide else (218, 4),
        "quantityField.w": (field - 68, 1),  # поле 880 при 980: минус юнит 60 и зазор 8
        "quantityField.h": (56, 1),
        "quantityField.radius": (16, 0),
        "stepper.w": (44, 1),
        "stepper.h": (44, 1),
        "stepper.radius": (12, 0),
        "unit.w": (60, 1),
        "unit.h": (56, 1),
        "unit.radius": (16, 0),
        "unit.font": (19, 0),
        "cta.w": (field, 1),
        "cta.h": (56, 1),
        "cta.radius": (16, 0),
        "typeChip.h": (36, 1),
        "direction.h": (36, 1),
        "account.h": (48, 1),
        # Отступ поля и зазор до степпера: если класс теряется при сборке, они становятся нулём.
        "quantityFieldPadRight": (6, 0),
        "stepperGapRight": (6, 0),
        "priceFieldPadLeft": (12, 0),
    }


def measure(url: str, width: int, height: int, open_list: str | None, pick: str | None = None) -> dict:
    backup = INDEX.with_suffix(".html.metrics-backup")
    shutil.copy(INDEX, backup)
    try:
        html = INDEX.read_text(encoding="utf-8")
        INDEX.write_text(html.replace("</body>", PROBE + "</body>", 1), encoding="utf-8")
        parts = []
        if open_list:
            parts.append(f"open={open_list}")
        if pick:
            parts.append(f"pick={pick}")
        hash_part = f"#{'&'.join(parts)}" if parts else ""
        profile = Path(tempfile.mkdtemp(prefix="metrics-"))
        result = subprocess.run(
            [
                "chromium", "--headless=new", "--disable-gpu", "--no-sandbox",
                f"--user-data-dir={profile}", "--hide-scrollbars", "--force-device-scale-factor=1",
                "--run-all-compositor-stages-before-draw", "--virtual-time-budget=12000",
                f"--window-size={width},{height}", "--dump-dom", f"{url}/{hash_part}",
            ],
            capture_output=True, text=True, check=False,
        )
        match = re.search(r'<pre id="metrics">(.*?)</pre>', result.stdout, re.S)
        if not match:
            sys.exit("проба не отработала: приложение не ответило или chromium не найден")
        return json.loads(match.group(1).replace("&quot;", '"').replace("&amp;", "&"))
    finally:
        shutil.move(backup, INDEX)


# Поля нет у рыночной и лучшей цены: там проверять нечего.
OPTIONAL = {"priceFieldPadLeft"}


def report(metrics: dict, width: int, check: bool, limit: bool = False) -> int:
    viewport = metrics.get("viewport") or {"w": width, "h": 0}
    width = int(viewport["w"])
    plan = expected(width)
    optional = OPTIONAL - {"priceFieldPadLeft"} if limit else OPTIONAL
    print(f"\nЭкран заявки: окно {viewport['w']}×{viewport['h']} px. Метрика: факт (ожидание ± допуск)\n")
    failures = 0
    for key, (wanted, tolerance) in plan.items():
        if "." not in key:
            value = metrics.get(key)
        else:
            name, prop = key.split(".")
            value = (metrics.get(name) or {}).get(prop)
        if value is None:
            if key in optional:
                print(f"  {key:26} —  (поля нет: не лимитная заявка)")
                continue
            print(f"  {key:26} —  (нет узла)")
            failures += 1
            continue
        actual = float(value.replace("px", "")) if isinstance(value, str) else float(value)
        ok = abs(actual - wanted) <= tolerance
        failures += 0 if ok else 1
        mark = "ok" if ok else "МИМО"
        print(f"  {key:26} {actual:>7.1f}  ({wanted} ± {tolerance})  {mark}")
    panel = metrics.get("sheetPanel")
    if panel:
        # Лист: панель 400 справа от 1024, иначе нижний лист во всю ширину окна.
        wanted_panel = 400 if width >= 1024 else width
        ok = abs(panel["w"] - wanted_panel) <= 1
        failures += 0 if ok else 1
        print(
            f"  {'sheetPanel.w':26} {panel['w']:>7.1f}  ({wanted_panel} ± 1)  "
            f"{'ok' if ok else 'МИМО'}"
        )

    extra = {
        k: v
        for k, v in metrics.items()
        if v and k in {"header", "sheet", "pill", "live", "listbox", "sheetPanel"}
    }
    print("\nСправочно:")
    for name, node in extra.items():
        print(
            f"  {name:10} {node['w']}×{node['h']} @{node['x']},{node['y']} "
            f"радиус {node['radius']} фон {node['bg']} шрифт {node['font']}"
        )
    if failures and check:
        print(f"\nРасхождений: {failures}")
        return 1
    print(f"\nРасхождений: {failures}" + (" (режим отчёта: код возврата 0)" if failures else ""))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:5173", help="адрес dev-сервера")
    parser.add_argument("--width", type=int, default=980)
    parser.add_argument("--height", type=int, default=1000)
    parser.add_argument("--open-sheet", action="store_true", help="открыть лист и померить панель")
    parser.add_argument("--open-type", action="store_true", help="открыть список типа заявки")
    parser.add_argument("--limit", action="store_true", help="выбрать лимитную заявку и померить поле цены")
    parser.add_argument("--check", action="store_true", help="вернуть 1 при расхождении")
    args = parser.parse_args()

    # «Проверка» открывает лист: у кнопки нет роли списка, ищем по подписи.
    open_list = "Тип заявки" if (args.open_type or args.limit) else ("Проверка" if args.open_sheet else None)
    pick = "Лимитная заявка" if args.limit else None
    metrics = measure(args.url, args.width, args.height, open_list, pick)
    return report(metrics, args.width, args.check, limit=args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
