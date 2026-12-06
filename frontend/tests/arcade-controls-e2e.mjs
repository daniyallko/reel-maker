import assert from "node:assert/strict";
import { chromium, firefox, webkit } from "playwright";

const base = process.env.CUTLINE_URL ?? "http://127.0.0.1:3000";
const browserName = process.env.GAME_TEST_BROWSER ?? "chromium";
const engine = { chromium, firefox, webkit }[browserName];
assert.ok(engine, `Unsupported test browser ${browserName}`);
const browser = await engine.launch({ headless: true });

try {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.context().addInitScript(() => {
    if (window.arcadeInputTestInstalled) return;
    window.arcadeInputTestInstalled = true;
    window.testPad = null;
    window.testJump = false;
    window.testBolt = false;
    Object.defineProperty(navigator, "getGamepads", { configurable: true, value: () => [null, window.testPad] });
    const fillRect = CanvasRenderingContext2D.prototype.fillRect;
    CanvasRenderingContext2D.prototype.fillRect = function (x, y, width, height) {
      if (this.canvas.closest(".arcade-stage")) {
        if (width === 22 && height === 19 && this.fillStyle === "#f8c968" && y < 385) window.testJump = true;
        if (width === 16 && height === 4 && this.fillStyle === "#93f7ff") window.testBolt = true;
      }
      return fillRect.call(this, x, y, width, height);
    };
  });
  await page.goto(base);
  await page.waitForFunction(() => document.activeElement?.id === "story-source");
  await page.getByLabel("Game mode").selectOption("run-and-gun");
  await page.getByRole("button", { name: "Play demo" }).click();
  await page.getByRole("button", { name: "Fire", exact: true }).waitFor();
  const area = page.getByLabel("Play area", { exact: true });
  const progress = page.getByLabel("Level progress");
  const pause = page.getByRole("button", { name: "Resume", exact: true });
  const reach = (x) => page.waitForFunction((value) => document.querySelector("progress")?.value >= value, x);
  const pad = (buttons = [], axis = 0, target = page) => target.evaluate(({ buttons, axis }) => {
    window.testPad = { index: 1, connected: true, mapping: "standard", axes: [axis],
      buttons: Array.from({ length: 17 }, (_, i) => ({ pressed: buttons.includes(i), value: Number(buttons.includes(i)) })) };
  }, { buttons, axis });

  await area.click();
  await page.keyboard.down("ArrowRight");
  await reach(130);
  await page.keyboard.up("ArrowRight");
  await area.press("Escape");
  await pause.waitFor();
  await area.press("KeyP");
  await pause.waitFor({ state: "hidden" });
  await area.press("KeyR");
  await page.waitForFunction(() => document.querySelector("progress")?.value === 76);

  await pad([0, 7, 15]);
  await page.getByText("Controller connected.", { exact: true }).waitFor();
  await reach(130);
  await page.waitForFunction(() => window.testJump);
  await page.waitForFunction(() => window.testBolt);
  await pad([9]);
  await pause.waitFor();
  const pausedAt = await progress.getAttribute("value");
  await page.waitForTimeout(150);
  assert.equal(await progress.getAttribute("value"), pausedAt, "Holding Menu does not toggle pause repeatedly");
  await pad();
  await page.waitForTimeout(100);
  await pad([9]);
  await pause.waitFor({ state: "hidden" });
  await pad([], .85);
  await reach(Number(pausedAt) + 60);
  await page.evaluate(() => { window.testPad = null; });
  await page.getByText("Connect a controller and press any button to use it.", { exact: true }).waitFor();
  await page.waitForTimeout(120);
  const disconnectedAt = await progress.getAttribute("value");
  await page.waitForTimeout(120);
  assert.equal(await progress.getAttribute("value"), disconnectedAt, "Disconnect releases movement");

  await page.getByRole("button", { name: "Share level" }).click();
  const [shared] = await Promise.all([
    page.waitForEvent("popup"), page.getByRole("link", { name: "Open shared level" }).click(),
  ]);
  shared.on("pageerror", (error) => errors.push(error.message));
  await shared.getByLabel("Level progress").waitFor();
  await shared.bringToFront();
  await pad([15], 0, shared);
  await shared.getByText("Controller connected.", { exact: true }).waitFor();
  await shared.waitForFunction(() => document.querySelector("progress")?.value >= 130);
  assert.deepEqual(errors, []);
  console.log(`${browserName}: arcade keyboard and simulated standard gamepad controls passed.`);
} finally {
  await browser.close();
}
