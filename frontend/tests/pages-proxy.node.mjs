import assert from "node:assert/strict";
import { test } from "node:test";
import { proxyOracle } from "../functions/_lib/origin.js";
import { onRequestGet } from "../functions/project/[[path]].js";

test("old project and player URLs redirect to static entry pages", async () => {
  const url = "https://studio.example.com";
  for (const [from, to] of [
    ["/project/sample", "/project/?id=sample"],
    ["/project/sample/play", "/project/play/?id=sample"],
  ]) {
    const response = onRequestGet({ request: new Request(url + from) });
    assert.equal(response.status, 308);
    assert.equal(response.headers.get("Location"), url + to);
  }
  assert.equal(onRequestGet({ request: new Request(url + "/project/play/?id=sample"), next: () => "static" }), "static");
});

test("Pages verifies Access and preserves media, uploads, and resumable event streams", async (context) => {
  const env = {
    BACKEND_ORIGIN: "https://oracle.example.com",
    CF_ACCESS_TEAM_DOMAIN: "https://team.cloudflareaccess.com",
    CF_ACCESS_AUD: "reel-app",
    ORIGIN_ACCESS_CLIENT_ID: "test-id",
    ORIGIN_ACCESS_CLIENT_SECRET: "test-secret",
    REEL_ORIGIN_SECRET: "test-backend-secret",
  };
  const { publicKey, privateKey } = await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]) },
    true, ["sign", "verify"],
  );
  const jwk = { ...await crypto.subtle.exportKey("jwk", publicKey), kid: "test" };
  const tokenPart = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  async function sign(aud) {
    const partial = `${tokenPart({ alg: "RS256", kid: "test" })}.${tokenPart({
      iss: env.CF_ACCESS_TEAM_DOMAIN, aud: [aud], exp: Date.now() / 1000 + 60,
    })}`;
    const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", privateKey, new TextEncoder().encode(partial));
    return partial + "." + Buffer.from(signature).toString("base64url");
  }
  const calls = [];
  const encoder = new TextEncoder();
  let terminalController;
  context.mock.method(globalThis, "fetch", async (target, init) => {
    const url = new URL(target);
    if (url.hostname === "team.cloudflareaccess.com") return Response.json({ keys: [jwk] });
    calls.push({ url, init });
    if (url.pathname.endsWith("/events")) {
      return new Response("data: ready\n\n", { headers: { "Content-Type": "text/event-stream" } });
    }
    if (url.pathname.endsWith("/terminal")) {
      const body = new ReadableStream({ start(controller) {
        terminalController = controller;
        controller.enqueue(encoder.encode(": connected\n\n"));
      } });
      return new Response(body, { headers: { "Content-Type": "text/event-stream", "X-Accel-Buffering": "no" } });
    }
    return new Response("a", { status: 206, headers: {
      "Content-Range": "bytes 0-0/10", "Content-Security-Policy": "frame-ancestors 'self'",
    } });
  });
  const address = "https://studio.example.com";
  const path = "/media/job/audio.wav?rev=3";
  const valid = await sign(env.CF_ACCESS_AUD);
  assert.equal((await proxyOracle({ request: new Request(address + path), env })).status, 401);
  const invalid = new Request(address + path, { headers: { "Cf-Access-Jwt-Assertion": await sign("other") } });
  assert.equal((await proxyOracle({ request: invalid, env })).status, 401);
  const response = await proxyOracle({ request: new Request(address + path, { headers: {
    "Cf-Access-Jwt-Assertion": valid, Range: "bytes=0-0", "X-Reel-Origin-Secret": "forged",
  } }), env });
  assert.equal(response.status, 206);
  assert.equal(response.headers.get("Content-Range"), "bytes 0-0/10");
  assert.equal(response.headers.get("Content-Security-Policy"), "frame-ancestors 'self'");
  assert.equal(calls[0].url.href, env.BACKEND_ORIGIN + path);
  assert.equal(calls[0].init.headers.get("Range"), "bytes=0-0");
  assert.equal(calls[0].init.headers.get("X-Reel-Origin-Secret"), env.REEL_ORIGIN_SECRET);
  assert.equal(calls[0].init.headers.get("Cf-Access-Jwt-Assertion"), null);
  const stream = await proxyOracle({ request: new Request(address + "/api/job/events", { headers: {
    "Cf-Access-Jwt-Assertion": valid, "Last-Event-ID": "8",
  } }), env });
  assert.equal(await stream.text(), "data: ready\n\n");
  assert.equal(calls[1].init.headers.get("Last-Event-ID"), "8");
  assert.equal((await proxyOracle({ request: new Request(address + "/api/job", {
    method: "POST", headers: { "Cf-Access-Jwt-Assertion": valid, Origin: "https://foreign.example.com" },
  }), env })).status, 403);
  const form = new FormData();
  form.set("source", "A visual reference");
  form.set("files", new File(["image content"], "reference.png", { type: "image/png" }));
  await proxyOracle({ request: new Request(address + "/api/job", {
    method: "POST", headers: { "Cf-Access-Jwt-Assertion": valid, Origin: address }, body: form,
  }), env });
  const upload = calls[2].init;
  assert.equal(upload.method, "POST");
  const forwarded = await new Response(upload.body, { headers: upload.headers }).formData();
  assert.equal(forwarded.get("source"), "A visual reference");
  assert.equal(forwarded.get("files").name, "reference.png");
  const terminal = await proxyOracle({ request: new Request(address + "/api/studio/projects/job/terminal", { headers: {
    "Cf-Access-Jwt-Assertion": valid, "Last-Event-ID": "14",
  } }), env });
  assert.equal(terminal.headers.get("Cache-Control"), "private, no-store, no-transform");
  assert.equal(terminal.headers.get("X-Accel-Buffering"), "no");
  assert.equal(calls[3].init.headers.get("Last-Event-ID"), "14");
  const reader = terminal.body.getReader();
  const decoder = new TextDecoder();
  assert.equal(decoder.decode((await reader.read()).value), ": connected\n\n");
  terminalController.enqueue(encoder.encode("id: 15\ndata: running\n\n"));
  assert.equal(decoder.decode((await reader.read()).value), "id: 15\ndata: running\n\n");
  terminalController.close();
});

test("Pages supports public studio mode while keeping origin credentials, CSRF checks, and client IP forwarding", async (context) => {
  const env = {
    BACKEND_ORIGIN: "https://oracle.example.com",
    ORIGIN_ACCESS_CLIENT_ID: "test-id",
    ORIGIN_ACCESS_CLIENT_SECRET: "test-secret",
    REEL_ORIGIN_SECRET: "test-backend-secret",
  };
  const calls = [];
  context.mock.method(globalThis, "fetch", async (target, init) => {
    calls.push({ url: new URL(target), init });
    return Response.json({ status: "ok" });
  });
  const address = "https://games.example.com";
  const ok = await proxyOracle({
    request: new Request(`${address}/api/games/ready`, { headers: { "CF-Connecting-IP": "203.0.113.10" } }),
    env,
  });
  assert.equal(ok.status, 200);
  assert.equal(calls[0].init.headers.get("CF-Access-Client-Id"), "test-id");
  assert.equal(calls[0].init.headers.get("X-Reel-Origin-Secret"), "test-backend-secret");
  assert.equal(calls[0].init.headers.get("X-Reel-Client-Ip"), "203.0.113.10");
  assert.equal(calls[0].init.headers.get("X-Reel-Dashboard-Assertion"), null);

  const csrf = await proxyOracle({
    request: new Request(`${address}/api/games/builds`, {
      method: "POST",
      headers: { Origin: "https://evil.example.com", "CF-Connecting-IP": "203.0.113.10" },
    }),
    env,
  });
  assert.equal(csrf.status, 403);

  const halfConfigured = await proxyOracle({
    request: new Request(`${address}/api/games/ready`),
    env: { ...env, CF_ACCESS_TEAM_DOMAIN: "https://team.cloudflareaccess.com" },
  });
  assert.equal(halfConfigured.status, 503);
});
