import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = process.env.CUTLINE_URL ?? "http://127.0.0.1:3000";
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  await page.goto(base);
  const artwork = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 192;
    canvas.height = 64;
    const ctx = canvas.getContext("2d");
    return ["#a43752", "#238a9b", "#8c3b92"].map((color) => {
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, 192, 64);
      return canvas.toDataURL();
    });
  });
  const jobs = new Map();
  const briefs = [];
  await page.route(/\/api\/games\/builds(?:\/|$|\?)/, async (route) => {
    const { pathname } = new URL(route.request().url());
    const [, , , , id, action] = pathname.split("/");
    if (!id) {
      const request = route.request().postDataJSON();
      const buildId = String(jobs.size + 1).padStart(22, "0");
      briefs.push(request);
      jobs.set(buildId, { status: "queued", title: request.brief.split("\n")[0], variant: jobs.size });
      return route.fulfill({ status: 202, json: { id: buildId } });
    }
    const record = jobs.get(id);
    if (!record) return route.fulfill({ status: 404, json: { detail: "Game build not found or expired." } });
    if (route.request().method() === "DELETE") {
      record.status = "cancelled";
      return route.fulfill({ status: 204 });
    }
    if (action === "retry") {
      record.status = "queued";
      return route.fulfill({ status: 202, json: { id } });
    }
    if (action === "package") {
      assert.equal(record.status, "complete");
      return route.fulfill({ json: {
        version: 3, kind: "original", build_id: id, title: record.title,
        premise: "This browser fixture uses a verified HTML5 game package.", objective: "Find the exit.",
        genre: "adventure", sound: false, music_volume: 65,
        controls: [{ label: "Move", keys: "Arrows" }],
        thumbnail_url: artwork[record.variant % artwork.length],
        qa_summary: { verified_frames: 4, console_errors: 0, canvas_changed: true, critic_scores: { visual_craft: 9 }, repair_rounds: 0 },
        html: "<!doctype html><html><body><canvas id='c' width='640' height='360'></canvas><script>const c=document.getElementById('c').getContext('2d');c.fillStyle='#123';c.fillRect(0,0,640,360);window.addEventListener('keydown',()=>{document.body.dataset.moved='1';});</script></body></html>",
      } });
    }
    const finished = record.status === "complete";
    return route.fulfill({ json: { status: record.status, attempt: record.retryAt ? 2 : 1,
      retry_at: record.retryAt ?? null, automatic_retries: record.retryAt ? 1 : 0, automatic_retry_limit: 2,
      error: record.retryAt ? "Antigravity is temporarily unavailable." : null,
      events: finished ? [{ sequence: 1, timestamp: Date.now() / 1000, stage: "playtest", kind: "result", text: "Playtest passed." }] : [] } });
  });

  const submit = async (description) => {
    await page.goto(base);
    await page.waitForFunction(() => document.activeElement?.id === "story-source");
    await page.getByRole("textbox", { name: "Game description" }).fill(description);
    await page.getByRole("button", { name: "Create game", exact: true }).click();
    await page.waitForURL(/\/game\/?\?build=/);
    return new URL(page.url()).searchParams.get("build");
  };
  const terminal = page.getByRole("region", { name: "Game build log" });
  const ready = "First frame drawn. The game is ready to play.";
  const first = await submit("Submarine Rescue\nUse swimming and oxygen.");
  await page.getByRole("heading", { name: "Creating your game" }).waitFor();
  await terminal.getByRole("status").filter({ hasText: "Building" }).waitFor();
  assert.equal(await page.getByRole("region", { name: "Generated HTML5 game" }).count(), 0);
  await page.reload();
  await page.getByRole("button", { name: "Cancel build" }).waitFor();
  jobs.get(first).status = "complete";
  await terminal.getByText(ready, { exact: true }).waitFor();
  await page.getByRole("heading", { name: "Submarine Rescue", exact: true }).waitFor();
  await page.locator("iframe.html5-frame").click();
  await page.keyboard.press("ArrowRight", { delay: 120 });

  const second = await submit("Submarine Rescue\nUse swimming and oxygen.");
  assert.notEqual(first, second);
  assert.notEqual(briefs[0].request_key, briefs[1].request_key);
  assert.equal(briefs[0].brief, briefs[1].brief);
  assert.equal(await page.getByRole("heading", { name: "Submarine Rescue", exact: true }).count(), 0);
  await page.getByRole("button", { name: "Cancel build" }).click();
  await terminal.getByRole("status").filter({ hasText: "Canceled" }).waitFor();
  await page.getByRole("button", { name: "Retry build" }).click();
  await page.getByRole("button", { name: "Cancel build" }).waitFor();
  assert.equal(new URL(page.url()).searchParams.get("build"), second);
  jobs.get(second).retryAt = Date.now() / 1000 + 10;
  await terminal.getByRole("status").filter({ hasText: "Auto-continuing" }).waitFor();
  await page.getByText(/Auto-continue 1\/2/).waitFor();
  await page.reload();
  await terminal.getByRole("status").filter({ hasText: "Auto-continuing" }).waitFor();
  assert.equal(await page.getByRole("button", { name: "Retry build" }).count(), 0);
  jobs.get(second).retryAt = null;
  jobs.get(second).status = "complete";
  await terminal.getByText(ready, { exact: true }).waitFor();

  await page.goto(base);
  await page.waitForFunction(() => document.activeElement?.id === "story-source");
  await page.getByRole("textbox", { name: "Game description" }).fill("Bakery");
  await page.locator("#source-files").setInputFiles({ name: "empty.txt", mimeType: "text/plain", buffer: Buffer.from(" ") });
  await page.getByRole("button", { name: "Create game", exact: true }).click();
  await terminal.getByText("empty.txt contains no readable text.", { exact: true }).waitFor();
  assert.equal(jobs.size, 2);
  console.log("Original builds, reload, cancel, retry, gameplay, and failed source handling passed.");
} finally {
  await browser.close();
}
