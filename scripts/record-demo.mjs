// Запись демо: CDP-скринкаст кадров с метками времени + сценарий RNFT → карточка → SBER → отправка.
import { chromium } from "playwright-core";
import { mkdirSync, writeFileSync } from "node:fs";

const APP = process.env.APP_URL || "http://localhost:5173/";
const OUT = process.env.FRAMES_DIR || "/home/yato/project/T-Invest/.backups/demo-run";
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
await context.close();
await browser.close();
