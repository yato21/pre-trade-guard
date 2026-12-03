// Запись демо: CDP-скринкаст кадров с метками времени.
// Сценарий: RNFT (цифры и карточка) → SBER (контраст по издержкам) → LKOH (аларм события: дивиденд)
// → отправка заявки. Мобильный экран 440×956 при 2× (кадры 880×1912), карточка прокручивается до текстов модели.
//
// Порядок съёмки и сборка видео описаны в docs/demo/scenario.md.
//
// Запуск (playwright-core не в зависимостях проекта):
//   cd .backups && mkdir -p pw && cd pw && npm i --cache ../npm-cache playwright-core
//   cd .. && cd .. && node scripts/record-demo.mjs          # или PLAYWRIGHT_CORE_DIR=...
import { mkdirSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

async function loadPlaywright() {
  const candidates = [];
  const configured = process.env.PLAYWRIGHT_CORE_DIR?.replace(/\/+$/, "");
  if (configured) {
    const base = pathToFileURL(`${configured}/`).href;
    candidates.push(new URL("playwright-core/index.js", base).href);
    candidates.push(new URL("index.js", base).href);
  }
  candidates.push(new URL("../.backups/pw/node_modules/playwright-core/index.js", import.meta.url).href);
  const normalize = (mod) => (mod && mod.chromium ? mod : mod?.default);
  for (const specifier of candidates) {
    try {
      const mod = normalize(await import(specifier));
      if (mod?.chromium) return mod;
    } catch (error) {
      if (!String(error?.code ?? "").includes("ERR_MODULE_NOT_FOUND")) throw error;
    }
  }
  try {
    const mod = normalize(await import("playwright-core"));
    if (mod?.chromium) return mod;
  } catch {
    console.error(
      "Не найден playwright-core. Установите его: cd .backups/pw && npm i --cache ../npm-cache playwright-core\n" +
      "Либо укажите PLAYWRIGHT_CORE_DIR: каталог с node_modules (например, .backups/pw) или сам каталог пакета.",
    );
    process.exit(2);
  }
  throw new Error("playwright-core найден, но не экспортирует chromium");
}

const { chromium } = await loadPlaywright();

const APP = process.env.APP_URL || "http://localhost:5173/";
const OUT = process.env.FRAMES_DIR || "demo-frames";
// Мобильный экран телефона: 440×956 логических пикселей при 2× — как iPhone 16 Pro Max.
const VIEW = { width: Number(process.env.VIEW_W || 440), height: Number(process.env.VIEW_H || 956) };
const SCALE = Number(process.env.VIEW_SCALE || 2);
mkdirSync(OUT, { recursive: true });
const marks = [];

const browser = await chromium.launch({
  executablePath: "/usr/bin/chromium",
  headless: true,
  args: ["--no-sandbox", `--force-device-scale-factor=${SCALE}`],
});
const context = await browser.newContext({
  viewport: VIEW,
  deviceScaleFactor: SCALE,
  isMobile: true,
  hasTouch: true,
});
const page = await context.newPage();
page.setDefaultTimeout(45_000);

const cdp = await context.newCDPSession(page);
let frame = 0;
const started = Date.now();
cdp.on("Page.screencastFrame", async ({ data, sessionId }) => {
  const name = `f_${String(frame++).padStart(5, "0")}.jpg`;
  writeFileSync(`${OUT}/${name}`, Buffer.from(data, "base64"));
  marks.push({ name, at: (Date.now() - started) / 1000 });
  await cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
});
await cdp.send("Page.startScreencast", {
  format: "jpeg",
  quality: 85,
  maxWidth: VIEW.width * SCALE,
  maxHeight: VIEW.height * SCALE,
  everyNthFrame: 1,
});

const pause = (seconds) => page.waitForTimeout(seconds * 1000);

const SHOTS = process.env.SHOTS_DIR || ".backups/demo-shots";
mkdirSync(SHOTS, { recursive: true });
let shot = 0;
async function checkpoint(label) {
  shot += 1;
  await page.screenshot({ path: `${SHOTS}/${String(shot).padStart(2, "0")}-${label}.png` }).catch(() => {});
}

/** Лист считается открытым, когда внутри диалога виден контентный блок карточки. */
const sheetVisible = () =>
  page
    .locator('[role="dialog"]')
    .getByText("Полные издержки")
    .first()
    .isVisible()
    .catch(() => false);

async function pick(ticker) {
  await page.keyboard.press("Escape").catch(() => {});
  await page.getByRole("button", { name: /Бумага:|Выбрать бумагу/ }).click();
  const search = page.getByPlaceholder("Тикер или название");
  await search.fill("");
  await search.type(ticker, { delay: 60 });
  await page.getByRole("option").first().click();
  await pause(2.5);
}

async function quantity(value) {
  const field = page.getByLabel("Количество");
  await field.click();
  await field.fill("");
  await field.type(value, { delay: 90 });
  await pause(5);
}

/** Дождаться расчёта: подсказка становится кнопкой и показывает издержки. */
async function waitHintReady(timeoutMs = 20_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const state = await page
      .evaluate(() => {
        const node = document.querySelector('[data-testid="live-hint"]');
        if (!node) return { tag: "", text: "" };
        return { tag: node.tagName, text: (node.textContent || "").trim() };
      })
      .catch(() => ({ tag: "", text: "" }));
    if (state.tag === "BUTTON" && /издержки/.test(state.text)) return true;
    await pause(0.5);
  }
  return false;
}

/** Открыть карточку: ждём готовности подсказки, кликаем один раз, проверяем контент внутри диалога. */
async function openCard() {
  for (let attempt = 1; attempt <= 4; attempt += 1) {
    if (await sheetVisible()) return true;
    await waitHintReady();
    const opened = await page
      .evaluate(() => {
        const button = document.querySelector('[data-testid="live-hint"]');
        if (!button || button.tagName !== "BUTTON") return false;
        button.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
        return true;
      })
      .catch(() => false);
    await pause(2);
    const visible = await sheetVisible();
    console.log(`  попытка ${attempt}: событие ${opened}, лист ${visible ? "виден" : "не виден"}`);
    if (visible) return true;
  }
  console.error("карточка не открылась — проверьте шаг");
  return false;
}

async function closeCard() {
  await page.keyboard.press("Escape").catch(() => {});
  await pause(1.5);
}

/** Прокрутить лист карточки: скролл-контейнер ищем только внутри диалога. */
async function scrollSheet(steps, hold = 1.7, delta = 230) {
  for (let index = 0; index < steps; index += 1) {
    await page.evaluate((step) => {
      const dialog = document.querySelector('[role="dialog"]');
      const scope = dialog ?? document;
      const container = [...scope.querySelectorAll("div")].find(
        (node) =>
          node.scrollHeight > node.clientHeight + 20 &&
          /auto|scroll/.test(getComputedStyle(node).overflowY),
      );
      if (container) container.scrollTop = Math.min(container.scrollTop + step, container.scrollHeight);
    }, delta);
    await pause(hold);
  }
}

/** Отправить заявку один раз и дождаться смены подписи (повторный клик отправил бы вторую заявку). */
async function send() {
  await page.getByTestId("order-cta").click({ timeout: 10_000 }).catch(() => {});
  const deadline = Date.now() + 25_000;
  let cta = "";
  while (Date.now() < deadline) {
    cta = (await page.getByTestId("order-cta").innerText().catch(() => "")).trim();
    if (cta.includes("отправлена")) return cta;
    await pause(1);
  }
  console.error("подпись кнопки не сменилась на «Заявка отправлена»");
  return cta;
}

await page.goto(APP, { waitUntil: "domcontentloaded" });
await pause(3);

// 1. RNFT: обычная заявка, цифры и полная карточка с прокруткой до текста модели
await pick("RNFT");
await quantity("300");
await pause(3);
await checkpoint("rnft-check");
console.log("RNFT карточка:", await openCard());
await checkpoint("rnft-card-top");
await pause(2);
await scrollSheet(3, 1.8);
await pause(4);
await scrollSheet(3, 1.8);
await pause(6);
await scrollSheet(2, 1.8);
await pause(6);
await checkpoint("rnft-card-bottom");
await closeCard();

// 2. SBER: контраст по издержкам
await pick("SBER");
await quantity("10");
await pause(3);
console.log("SBER карточка:", await openCard());
await checkpoint("sber-card-top");
await pause(2);
await scrollSheet(3, 1.8);
await pause(4);
await scrollSheet(3, 1.8);
await pause(6);
await checkpoint("sber-card-bottom");
await closeCard();

// 3. LKOH: аларм события (дивиденд) и объяснение причин
await pick("LKOH");
await quantity("10");
await pause(3);
console.log("LKOH карточка:", await openCard());
await checkpoint("lkoh-card-top");
await pause(2);
await scrollSheet(3, 1.8);
await pause(4);
await scrollSheet(3, 1.8);
await pause(7);
await scrollSheet(2, 1.8);
await pause(7);
await checkpoint("lkoh-card-bottom");
await closeCard();

// 4. Отправка заявки: возвращаемся к основной бумаге и завершаем цикл статусом
await pick("RNFT");
await quantity("300");
await pause(3);
const cta = await send();
console.log("CTA после отправки:", cta);
await checkpoint("order-sent");
await pause(5);

await cdp.send("Page.stopScreencast");
writeFileSync(`${OUT}/marks.json`, JSON.stringify(marks, null, 0));
console.log("кадров:", frame, "| длительность, с:", ((Date.now() - started) / 1000).toFixed(1));
console.log("кадры и marks.json:", OUT, "— сборка видео описана в docs/demo/scenario.md");
await context.close();
await browser.close();
