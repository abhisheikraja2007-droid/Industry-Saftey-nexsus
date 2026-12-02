import { chromium } from 'playwright';
import fs from 'node:fs';
import path from 'node:path';

const outDir = path.resolve('artifacts/qa/screenshots');
fs.mkdirSync(outDir, { recursive: true });

const baseUrl = 'http://127.0.0.1:3000';
const routes = ['/', '/alerts', '/reports', '/permits', '/trends', '/ppe'];

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();

const consoleErrors = [];
const pageErrors = [];
page.on('console', (msg) => {
  if (msg.type() === 'error') consoleErrors.push(msg.text());
});
page.on('pageerror', (err) => pageErrors.push(String(err)));

const routeResults = [];
for (const r of routes) {
  await page.goto(`${baseUrl}${r}`, { waitUntil: 'domcontentloaded', timeout: 15000 });
  await page.waitForTimeout(800);
  const title = await page.title();
  const bodyLen = await page.evaluate(() => document.body.innerText.trim().length);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  routeResults.push({ route: r, title, bodyLen, overflow });
  const name = r === '/' ? 'dashboard' : r.slice(1);
  await page.screenshot({ path: path.join(outDir, `${name}.png`), fullPage: true });
}

await page.setViewportSize({ width: 390, height: 844 });
await page.goto(`${baseUrl}/`, { waitUntil: 'domcontentloaded', timeout: 15000 });
await page.waitForTimeout(600);
const mobileOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
await page.screenshot({ path: path.join(outDir, 'mobile.png'), fullPage: true });

await browser.close();

console.log(JSON.stringify({ routeResults, mobileOverflow, consoleErrorsCount: consoleErrors.length, pageErrorsCount: pageErrors.length, pageErrors }, null, 2));
