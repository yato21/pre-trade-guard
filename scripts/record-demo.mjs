// Запись демо: CDP-скринкаст кадров с метками времени + сценарий RNFT → карточка → SBER → отправка.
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
mkdirSync(OUT, { recursive: true });
const marks = [];

const browser = await chromium.launch({ executablePath: "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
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
await cdp.send("Page.startScreencast", { format: "jpeg", quality: 82, maxWidth: 1280, maxHeight: 900, everyNthFrame: 1 });

async function pick(ticker) {
  await page.keyboard.press("Escape").catch(() => {});
  await page.getByRole("button", { name: /Бумага:|Выбрать бумагу/ }).click();
  const search = page.getByPlaceholder("Тикер или название");
  await search.fill("");
  await search.type(ticker, { delay: 55 });
  await page.getByRole("option").first().click();
  await page.waitForTimeout(3000);
}

async function quantity(value) {
  const field = page.getByLabel("Количество");
  await field.click();
  await field.fill(value);
  await page.waitForTimeout(3000);
}

async function send() {
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    await page.getByTestId("order-cta").click({ timeout: 10_000 }).catch(() => {});
    await page.waitForTimeout(3500);
    const cta = (await page.getByTestId("order-cta").innerText()).trim();
    if (cta.includes("отправлена")) return cta;
  }
  return (await page.getByTestId("order-cta").innerText()).trim();
}

await page.goto(APP, { waitUntil: "domcontentloaded" });
await page.waitForTimeout(2000);
await pick("RNFT");
await quantity("300");
await page.waitForTimeout(1500);
// Полная карточка последствий: «Разобрать ›»
await page.getByTestId("live-hint").click({ timeout: 8000 }).catch(() => {});
await page.waitForTimeout(4000);
await page.keyboard.press("Escape").catch(() => {});
await page.waitForTimeout(1200);
await pick("SBER");
await quantity("10");
await page.waitForTimeout(2000);
const cta = await send();
console.log("CTA после отправки:", cta);
await page.waitForTimeout(2000);

await cdp.send("Page.stopScreencast");
writeFileSync(`${OUT}/marks.json`, JSON.stringify(marks, null, 0));
console.log("кадров:", frame, "| длительность, с:", ((Date.now() - started) / 1000).toFixed(1));
console.log("кадры и marks.json:", OUT, "— сборка видео описана в docs/demo/scenario.md");
await context.close();
await browser.close();
