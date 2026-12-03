import assert from "node:assert/strict";
import { chromium } from "playwright";

const id = process.env.CUTLINE_EDITOR_TEST_PROJECT;
if (!id || !/^[a-zA-Z0-9_-]{1,128}$/.test(id)) {
  throw new Error("Set CUTLINE_EDITOR_TEST_PROJECT to a completed HTML reel ID.");
}
const base = process.env.CUTLINE_URL ?? "http://127.0.0.1:3000";
const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const response = await page.request.get(`${base}/api/studio/projects/${id}/edit`);
  assert.equal(response.ok(), true);
  const { total_frames: frames } = await response.json();
  const samples = Math.min(20, frames - 1);
  assert.ok(samples > 0, "The reel must contain more than one frame.");

  await page.goto(`${base}/project/?id=${id}`);
  await page.locator(".html-reel-viewport iframe").waitFor();
  await page.locator(".html-reel-loading").waitFor({ state: "hidden" });
  await page.evaluate(() => performance.clearMeasures("reel-frame-paint"));
  for (let index = 0; index < samples; index += 1) {
    await page.getByRole("button", { name: "Next frame", exact: true }).click();
    await page.waitForFunction(count =>
      performance.getEntriesByName("reel-frame-paint", "measure").length >= count, index + 1);
  }
  const values = await page.evaluate(() => performance.getEntriesByName("reel-frame-paint", "measure")
    .map(entry => entry.duration).sort((a, b) => a - b));
  console.log(JSON.stringify({ samples: values.length, p95_ms: Number(values[Math.ceil(values.length * .95) - 1].toFixed(2)) }));
} finally {
  await browser.close();
}
