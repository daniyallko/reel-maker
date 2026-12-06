import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { chromium } from "playwright";

const base = process.env.CUTLINE_URL ?? "http://127.0.0.1:3000";
const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 950 } });
  const fixtures = await Promise.all(Array.from({ length: 10 }, (_, i) => readFile(
    new URL("../test-results/benchmark-games/" + String(i + 1).padStart(2, "0") + ".json", import.meta.url),
    "utf8",
  ).then(JSON.parse)));
  const assets = fixtures.flatMap((game) => game.assets.map((asset) => asset.digest));
  assert.equal(new Set(assets).size, 80);
  const packages = new Map(fixtures.map((game) => [game.build_id, game]));
  const runtimeLabels = { tactical: "Tactical arena", lanes: "Lane strategy", royale: "Survival arena",
    extraction: "Extraction", hero: "Hero arena", idle: "Idle workshop", craft: "Crafting sandbox",
    deck: "Deck battle", delivery: "Delivery course" };
  await page.route(/\/api\/games\/published\/[^/?]+$/, async (route) => {
    const id = new URL(route.request().url()).pathname.split("/").at(-1);
    const game = packages.get(id);
    if (game) await route.fulfill({ json: game });
    else await route.fallback();
  });

  for (const game of fixtures) {
    const mode = game.scenario.mode;
    await page.goto(base + "/game/?game=" + game.build_id);
    await page.getByRole("heading", { name: game.title, exact: true }).waitFor();
    const player = page.getByRole("region", { name: runtimeLabels[mode], exact: true });
    if (mode === "idle") {
      const collect = player.getByRole("button", { name: "Collect " + game.scenario.collectible, exact: true });
      for (let i = 0; i < 4; i++) await collect.click();
      await player.getByRole("button", { name: "Upgrade for 4 points", exact: true }).click();
      await player.getByText("1 passive points per cycle", { exact: true }).waitFor();
    } else if (mode === "deck") {
      await player.getByRole("button", { name: /Lumen Ray/ }).click();
      await player.getByRole("button", { name: /Prism Beam/ }).click();
      await player.getByRole("button", { name: "Add upgraded strike" }).click();
      await player.getByRole("heading", { name: /Encounter 2/ }).waitFor();
    } else {
      await player.getByRole("button", { name: "Play", exact: true }).click();
      const firstFrame = await player.locator("canvas").evaluate((canvas) => canvas.toDataURL());
      await page.keyboard.press("ArrowRight", { delay: 330 });
      const movedFrame = await player.locator("canvas").evaluate((canvas) => canvas.toDataURL());
      assert.notEqual(movedFrame, firstFrame, game.title + " responds to keyboard input");
      if (mode === "tactical") {
        await page.keyboard.press("Space", { delay: 180 });
        await player.getByText("Energy cell 4", { exact: true }).waitFor();
        await page.keyboard.press("r", { delay: 180 });
        await player.getByText("Energy cell 5", { exact: true }).waitFor();
      }
    }
    assert.equal(await player.getByRole("alert").count(), 0, game.title + " rendered without a player error");
  }
  console.log("Chromium opened and interacted with all ten original game benchmark packages.");
} finally {
  await browser.close();
}
