import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = process.env.CUTLINE_URL ?? "http://127.0.0.1:3000";
const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.goto(base);
  await page.waitForFunction(() => document.activeElement?.id === "story-source");
  await page.getByRole("textbox", { name: "Game description" }).fill("Lantern survey\nCollectible: Map clue");
  await page.getByRole("button", { name: "Create game", exact: true }).click();
  await page.getByRole("heading", { name: "Lantern survey" }).waitFor();
  await page.getByRole("button", { name: "Edit level", exact: true }).click();
  const platform = page.getByRole("button", { name: /^Move platform 1,/ });
  await platform.scrollIntoViewIfNeeded();
  const label = await platform.getAttribute("aria-label");
  const position = await platform.boundingBox();
  assert.ok(position);
  await page.mouse.move(position.x + position.width / 2, position.y + position.height / 2);
  await page.mouse.down();
  await page.mouse.move(position.x + position.width / 2 + 32, position.y + position.height / 2, { steps: 5 });
  await page.mouse.up();
  assert.notEqual(await platform.getAttribute("aria-label"), label);
  await page.getByRole("button", { name: "Save to Projects" }).click();
  await page.getByText("Revision 1 saved").waitFor();
  await page.getByLabel("Level title", { exact: true }).fill("Lantern survey at dusk");
  await page.getByRole("button", { name: "Save revision", exact: true }).click();
  await page.getByText("Revision 2 saved").waitFor();
  await page.reload();
  await page.getByRole("heading", { name: "Lantern survey at dusk" }).waitFor();
  await page.getByLabel("Revision history").selectOption("1");
  await page.getByRole("button", { name: "Load revision" }).click();
  await page.getByRole("heading", { name: "Lantern survey", exact: true }).waitFor();
  await page.getByRole("button", { name: "Share level" }).click();
  const link = page.getByRole("link", { name: "Open shared level" });
  await link.waitFor();
  const shared = await link.getAttribute("href");
  assert.ok(shared);
  await page.goto(new URL("/projects/", base).href);
  const revoke = page.getByRole("button", { name: "Revoke share for Lantern survey", exact: true }).first();
  await revoke.click();
  await page.goto(shared);
  await page.getByRole("alert").filter({ hasText: "Game not found." }).waitFor();

  await page.goto(new URL("/puzzles/", base).href);
  await page.locator('[data-game-builder-ready="true"]').waitFor();
  await page.getByLabel("What are we learning?").fill("Growing a seed\nPlant | Put the seed in soil.\nWater | Moisten the soil.\nSprout | Watch for growth.");
  await page.getByRole("button", { name: "Create game", exact: true }).click();
  await page.getByRole("heading", { name: "Review cards against the source" }).waitFor();
  await page.getByRole("button", { name: "Share game", exact: true }).click();
  await page.getByRole("alert").filter({ hasText: "Review the cards" }).waitFor();
  await page.getByRole("button", { name: "Confirm card review", exact: true }).click();
  await page.getByRole("button", { name: "Share game", exact: true }).click();
  await page.getByRole("link", { name: "Open shared game" }).waitFor();
  console.log("Saved revisions, map dragging, share revocation, and puzzle source review passed.");
} finally {
  await browser.close();
}
