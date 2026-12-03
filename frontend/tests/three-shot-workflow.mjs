import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const base = process.env.CUTLINE_URL ?? "http://127.0.0.1:3000";
const baseOrigin = new URL(base).origin;
const apiOrigin = process.env.CUTLINE_API_URL ?? "http://127.0.0.1:8008";
const projectId = process.env.CUTLINE_THREE_SHOT_ID ?? "three-shot-e2e";
const dataDir = process.env.CUTLINE_DATA_DIR;
const auditMedia = process.env.CUTLINE_AUDIT_MEDIA === "1";

const routeToApi = async (route) => {
  const url = new URL(route.request().url());
  if (url.origin !== baseOrigin || (!url.pathname.startsWith("/api/") && !url.pathname.startsWith("/media/"))) {
    return route.continue();
  }
  try {
    const response = await route.fetch({ url: `${apiOrigin}${url.pathname}${url.search}`, timeout: 95000 });
    await route.fulfill({ response });
  } catch {
    await route.abort().catch(() => {});
  }
};

const browser = await chromium.launch({ headless: true });
const pageErrors = [];

async function assertWorkspaceLayout(page, mobile = false) {
  const selectors = [".html-reel-viewport", ".html-reel-controls", ".reel-timeline", ".html-reel-tools"];
  if (mobile) selectors.push(".mobile-playhead-dock", ".shot-inspector[data-sheet-open='true']");
  const overlaps = await page.evaluate((selectors) => {
    const boxes = selectors.map((selector) => [selector, document.querySelector(selector)?.getBoundingClientRect()])
      .filter(([, box]) => box?.width && box.height);
    return boxes.flatMap(([a, first], i) => boxes.slice(i + 1).filter(([b, second]) => {
      if (a === ".html-reel-tools" && b.startsWith(".shot-inspector")) return false;
      return Math.min(first.right, second.right) - Math.max(first.left, second.left) > 1 &&
        Math.min(first.bottom, second.bottom) - Math.max(first.top, second.top) > 1;
    }).map(([b]) => `${a} overlaps ${b}`));
  }, selectors);
  assert.deepEqual(overlaps, [], `${page.viewportSize().width}×${page.viewportSize().height} ${overlaps.join(", ")}`);
}

try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on("pageerror", (error) => pageErrors.push(error.message));

  await page.route("**/*", routeToApi);

  await page.goto(`${base}/project/?id=${projectId}`);
  const inspector = page.getByRole("region", { name: "Shot inspector" });
  await inspector.waitFor({ timeout: 30000 });
  await page.locator(".html-reel-loading").waitFor({ state: "hidden", timeout: 20000 });
  for (const [width, height] of [[1440, 900], [1280, 720], [1060, 768]]) {
    await page.setViewportSize({ width, height });
    for (const y of [0, 180]) {
      await page.evaluate((offset) => window.scrollTo(0, offset), y);
      await assertWorkspaceLayout(page);
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.evaluate(() => window.scrollTo(0, 0));

  const initialEdit = await page.request.get(`${apiOrigin}/api/studio/projects/${projectId}/edit`).then((r) => r.json());
  assert.equal(initialEdit.shot_plan.shots.length, 3);
  const initialShot1Take = initialEdit.shot_plan.shots[0].approved_take_id;
  const initialShot3Take = initialEdit.shot_plan.shots[2].approved_take_id;

  // Select Shot 2 and edit opening/ending keyframed framing, then save as a new candidate take.
  await page.getByRole("button", { name: /Shot 2/i }).click();
  await page.getByPlaceholder("e.g. Tight sprocket push").fill("Close push right");
  await page.getByLabel("opening zoom").fill("1.05");
  await page.getByLabel("ending zoom").fill("1.55");
  await page.getByLabel("ending pan X").fill("0.14");
  await page.getByLabel("ending focus X").fill("0.62");
  await page.getByLabel("Easing").selectOption("linear");
  await page.getByRole("button", { name: "Save as new take" }).click();

  await page.waitForFunction(() => {
    const select = document.querySelector('select[aria-label="Compare take"]');
    return select && select.options.length === 2;
  });

  // Verify both takes' opening and ending preview images render and differ visually.
  const approvedOpen = await page.getByAltText(/Approved take .* opening frame/i);
  const approvedEnd = await page.getByAltText(/Approved take .* ending frame/i);
  const candidateOpen = await page.getByAltText(/Candidate take .* opening frame/i);
  const candidateEnd = await page.getByAltText(/Candidate take .* ending frame/i);
  await Promise.all([approvedOpen.waitFor(), approvedEnd.waitFor(), candidateOpen.waitFor(), candidateEnd.waitFor()]);
  const approvedOpenSrc = await approvedOpen.getAttribute("src");
  const candidateEndSrc = await candidateEnd.getAttribute("src");
  const [imgA, imgB] = await Promise.all([
    page.request.get(`${apiOrigin}${approvedOpenSrc}`).then((r) => r.body()),
    page.request.get(`${apiOrigin}${candidateEndSrc}`).then((r) => r.body()),
  ]);
  assert.ok(imgA.length > 100 && imgB.length > 100);
  assert.notDeepEqual(imgA, imgB);

  // Approve the candidate take, reload, and verify shot 1 & 3 retained their approved takes.
  await page.getByRole("button", { name: "Approve take" }).click();
  await page.waitForFunction(() => {
    const btn = [...document.querySelectorAll("button")].find((b) => b.textContent?.includes("Restore previous take"));
    return Boolean(btn && !btn.disabled);
  });
  await page.reload();
  await inspector.waitFor({ timeout: 30000 });
  await page.locator(".html-reel-loading").waitFor({ state: "hidden", timeout: 20000 });

  const afterApprove = await page.request.get(`${apiOrigin}/api/studio/projects/${projectId}/edit`).then((r) => r.json());
  assert.equal(afterApprove.shot_plan.shots[0].approved_take_id, initialShot1Take);
  assert.equal(afterApprove.shot_plan.shots[2].approved_take_id, initialShot3Take);
  assert.notEqual(afterApprove.shot_plan.shots[1].approved_take_id, "take-2a");
  const approvedTake2 = afterApprove.shot_plan.shots[1].approved_take_id;

  // Verify scrubbing across shots makes zero AI calls and captures editor canvas/caption states.
  const aiRequests = [];
  page.on("request", (req) => {
    if (req.url().includes("/draft") || req.url().includes("scene-draft")) aiRequests.push(req.url());
  });
  const slider = page.getByRole("slider", { name: "Scrub reel frame" });
  const checkFrames = [10, 90, 135, 180, 210];
  const editorSamples = [];
  for (const frame of checkFrames) {
    await page.evaluate(() => performance.clearMeasures("reel-frame-paint"));
    await slider.fill(String(frame));
    await page.waitForFunction(() => performance.getEntriesByName("reel-frame-paint").length > 0, undefined, { timeout: 10000 });
    const frameLocator = page.frameLocator(".html-player iframe");
    const caption = (await frameLocator.locator("#reel-caption-layer").innerText().catch(() => "")).trim();
    const canvas = await frameLocator.locator("#stage").evaluate((el) => el.toDataURL("image/png"));
    editorSamples.push({ frame, caption, canvas });
  }
  assert.deepEqual(aiRequests, [], "Scrubbing must make zero AI calls");

  // Verify standalone playback agrees on cuts, canvas frames, and captions.
  const standalone = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  standalone.on("pageerror", (error) => pageErrors.push(error.message));
  await standalone.route("**/*", routeToApi);
  await standalone.goto(`${base}/project/play/?id=${projectId}`);
  await standalone.locator(".html-reel-loading").waitFor({ state: "hidden", timeout: 20000 });
  const standaloneSlider = standalone.getByRole("slider", { name: "Scrub reel frame" });
  for (const expected of editorSamples) {
    await standalone.evaluate(() => performance.clearMeasures("reel-frame-paint"));
    await standaloneSlider.fill(String(expected.frame));
    await standalone.waitForFunction(() => performance.getEntriesByName("reel-frame-paint").length > 0);
    const frameLocator = standalone.frameLocator(".html-player iframe");
    const caption = (await frameLocator.locator("#reel-caption-layer").innerText().catch(() => "")).trim();
    const canvas = await frameLocator.locator("#stage").evaluate((el) => el.toDataURL("image/png"));
    assert.equal(caption, expected.caption, `Caption mismatch at frame ${expected.frame}`);
    assert.equal(canvas, expected.canvas, `Canvas mismatch at frame ${expected.frame}`);
  }
  await standalone.unrouteAll({ behavior: "ignoreErrors" });
  await standalone.close();

  // Verify mobile layout: persistent quick playhead bar, shot controls sheet, zero horizontal overflow.
  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  mobile.on("pageerror", (error) => pageErrors.push(error.message));
  await mobile.route("**/*", routeToApi);
  await mobile.goto(`${base}/project/?id=${projectId}`);
  await mobile.locator(".html-reel-loading").waitFor({ state: "hidden", timeout: 20000 });
  await mobile.getByRole("region", { name: "Quick playhead bar" }).waitFor();
  assert.equal(await mobile.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), true);
  await mobile.getByRole("button", { name: /Shot controls/i }).click();
  assert.equal(await mobile.getByRole("region", { name: "Shot inspector" }).getAttribute("data-sheet-open"), "true");
  await assertWorkspaceLayout(mobile, true);
  await mobile.evaluate(() => window.scrollBy(0, 240));
  await assertWorkspaceLayout(mobile, true);
  await mobile.getByRole("button", { name: "Done" }).click();
  await mobile.unrouteAll({ behavior: "ignoreErrors" });
  await mobile.close();

  let expectedDuration = 9;
  const paritySamples = [];
  if (auditMedia) {
    const api = `${apiOrigin}/api/studio/projects/${projectId}`;
    const refreshed = async () => page.request.get(`${api}/edit`).then((response) => response.json());
    const png = await page.evaluate(() => {
      const canvas = document.createElement("canvas");
      canvas.width = 64;
      canvas.height = 64;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#cf5a36";
      ctx.fillRect(0, 0, 64, 64);
      return canvas.toDataURL().split(",")[1];
    });
    await page.getByLabel("New asset name").fill("QA accent tile");
    await page.getByLabel("New asset category").selectOption("graphic");
    await page.getByLabel("Asset file").setInputFiles({ name: "accent.png", mimeType: "image/png", buffer: Buffer.from(png, "base64") });
    const uploaded = page.waitForResponse((response) => response.request().method() === "POST" && response.url().endsWith("/assets"));
    await page.getByRole("button", { name: "Upload asset" }).click();
    assert.equal((await uploaded).ok(), true);
    await page.getByText("Assets and look", { exact: true }).click();
    await page.getByRole("button", { name: "Attach QA accent tile" }).click();
    await page.getByLabel("Exposure").fill("1.15");
    const savedLook = page.waitForResponse((response) => response.request().method() === "POST" && response.url().endsWith("/assets/looks"));
    await page.getByLabel("Look preset name").fill("QA warm light");
    await page.getByRole("button", { name: "Save look preset" }).click();
    assert.equal((await savedLook).ok(), true);
    await page.getByText("Continuity", { exact: true }).click();
    await page.locator(".shot-continuity-panel").waitFor();
    assert.equal((await page.request.get(`${api}/continuity`)).ok(), true);

    await page.getByRole("button", { name: /Shot 2/i }).click();
    await page.getByText("Audio and voice", { exact: true }).click();
    await page.getByLabel("Voice line text").fill("Torque transfers in 14 ms.");
    await page.getByLabel("Voice emphasis").selectOption("energized");
    await page.getByLabel("Voice pace").selectOption("0.9");
    await page.getByLabel("Pause before line (ms)").fill("100");
    const audition = page.waitForResponse((response) => response.request().method() === "POST" && response.url().endsWith("/audition"));
    await page.getByRole("button", { name: "Audition local voice" }).click();
    assert.equal((await audition).ok(), true);
    const approved = page.waitForResponse((response) => response.request().method() === "POST" && /\/voice\/.*\/approve\?/.test(response.url()));
    await page.getByRole("button", { name: "Approve voice retake" }).click();
    const approval = await approved;
    assert.equal(approval.ok(), true, await approval.text());
    const updated = await refreshed();
    assert.notEqual(updated.audio_url, afterApprove.audio_url);

    const speed = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().includes("/edit?"));
    await page.getByLabel("Clip visual speed").selectOption("2");
    assert.equal((await speed).ok(), true);
    const curve = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().includes("/edit?"));
    await page.getByLabel("Clip speed curve").selectOption("ramp_in");
    assert.equal((await curve).ok(), true);
    const spedUp = await refreshed();
    assert.equal(spedUp.clips[1].speed, 2);
    assert.equal(spedUp.clips[1].independent_narration, true);
    assert.equal(spedUp.clips[1].speed_curve, "ramp_in");
    expectedDuration = spedUp.total_frames / 30;

    const layers = page.getByRole("group", { name: "Timeline layers" });
    const layerAdded = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().includes("/edit?"));
    await layers.getByRole("button", { name: "Add layer at playhead" }).click();
    assert.equal((await layerAdded).ok(), true);
    const layerSaved = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().includes("/edit?"));
    await layers.getByLabel("Title text").fill("QA timing title");
    await layers.getByLabel("Layer first frame").fill("2");
    await layers.getByLabel("Layer end frame").fill("12");
    await layers.getByRole("button", { name: "Save layer" }).click();
    assert.equal((await layerSaved).ok(), true);
    await page.locator(".html-reel-loading").waitFor({ state: "hidden" });
    await page.getByRole("slider", { name: "Scrub reel frame" }).fill("8");
    await page.frameLocator(".html-player iframe").getByText("QA timing title", { exact: true }).waitFor();
    const layerRemoved = page.waitForResponse((response) => response.request().method() === "PUT" && response.url().includes("/edit?"));
    await layers.getByRole("button", { name: "Remove layer" }).click();
    assert.equal((await layerRemoved).ok(), true);

    const listen = await browser.newPage();
    await listen.route("**/*", routeToApi);
    await listen.goto(`${base}/project/play/?id=${projectId}`);
    await listen.locator(".html-reel-loading").waitFor({ state: "hidden" });
    await listen.getByRole("slider", { name: "Scrub reel frame" }).fill(String(spedUp.clips[1].offset + 3));
    await listen.getByRole("button", { name: "Play", exact: true }).click();
    await listen.waitForFunction(() => document.querySelector(".html-player audio")?.currentTime > 3.15);
    const playedDuration = await listen.locator(".html-player audio").evaluate((element) => element.duration);
    assert.ok(Math.abs(playedDuration - expectedDuration) < 0.1);
    const playback = listen.getByRole("slider", { name: "Scrub reel frame" });
    for (const frame of [15, spedUp.clips[1].offset + 13, spedUp.clips[2].offset + 12]) {
      await listen.evaluate(() => performance.clearMeasures("reel-frame-paint"));
      await playback.fill(String(frame));
      await listen.waitForFunction(() => performance.getEntriesByName("reel-frame-paint").length > 0);
      const canvas = await listen.frameLocator(".html-player iframe").locator("#stage").evaluate((node) => node.toDataURL());
      paritySamples.push({ frame, png: Buffer.from(canvas.split(",")[1], "base64") });
    }
    await listen.unrouteAll({ behavior: "ignoreErrors" });
    await listen.close();
  }

  // Trigger explicit Download video export and verify the real MP4 uses the approved revision.
  const exportResPromise = page.waitForResponse((res) => res.request().method() === "POST" && res.url().includes("/exports?"));
  await page.getByRole("button", { name: "Download video", exact: true }).click();
  const exportJob = await (await exportResPromise).json();
  await page.getByRole("link", { name: "Save MP4" }).waitFor({ timeout: 120000 });

  const mp4Path = dataDir ? path.join(dataDir, projectId, "output", `video-${exportJob.revision}.mp4`) : null;
  if (mp4Path && fs.existsSync(mp4Path)) {
    const probe = spawnSync("ffprobe", ["-v", "error", "-show_entries", "format=duration:stream=width,height,codec_name,codec_type,r_frame_rate", "-of", "json", mp4Path], { encoding: "utf-8" });
    assert.equal(probe.status, 0, probe.stderr);
    const parsed = JSON.parse(probe.stdout);
    assert.ok(Math.abs(Number(parsed.format.duration) - expectedDuration) <= 0.1, `Unexpected MP4 duration ${parsed.format.duration}`);
    const video = parsed.streams.find((s) => s.codec_type === "video");
    const audio = parsed.streams.find((s) => s.codec_type === "audio");
    assert.equal(video?.width, 1080);
    assert.equal(video?.height, 1920);
    assert.equal(video?.codec_name, "h264");
    assert.equal(audio?.codec_name, "aac");
    for (const { frame, png } of paritySamples) {
      const filter = "crop=900:1000:90:400,scale=180:200,format=rgb24";
      const pixels = [
        spawnSync("ffmpeg", ["-v", "error", "-i", "pipe:0", "-vf", filter, "-frames:v", "1", "-f", "rawvideo", "pipe:1"], { input: png }),
        spawnSync("ffmpeg", ["-v", "error", "-i", mp4Path, "-vf", `select=eq(n\\,${frame}),${filter}`, "-frames:v", "1", "-f", "rawvideo", "pipe:1"]),
      ];
      for (const result of pixels) assert.equal(result.status, 0, result.stderr.toString());
      const [browserPixels, moviePixels] = pixels.map((result) => result.stdout);
      assert.equal(moviePixels.length, browserPixels.length);
      const delta = browserPixels.reduce((sum, component, index) => sum + Math.abs(component - moviePixels[index]), 0) / browserPixels.length;
      assert.ok(delta < 4, `Frame ${frame} differs from the decoded MP4 by ${delta}`);
      console.log(`Frame ${frame} motion MAE ${delta.toFixed(2)}/255`);
    }
  }

  await page.unrouteAll({ behavior: "ignoreErrors" });
  assert.deepEqual(pageErrors, [], pageErrors.join(" | "));
  console.log(JSON.stringify({ status: "passed", projectId, approvedTake2, exportRevision: exportJob.revision, expectedDuration, auditMedia }, null, 2));
} finally {
  await browser.close();
}
