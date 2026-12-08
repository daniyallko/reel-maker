const jwks = new Map();
const FORWARDED = ["accept", "content-type", "range", "if-range", "if-none-match", "if-modified-since", "last-event-id"];

function decode(value) {
  return Uint8Array.from(atob(value.replace(/-/g, "+").replace(/_/g, "/")), (byte) => byte.charCodeAt(0));
}

async function keysFor(issuer) {
  const cached = jwks.get(issuer);
  if (cached && cached.until > Date.now()) return cached.keys;
  const response = await fetch(new URL("/cdn-cgi/access/certs", issuer));
  if (!response.ok) throw new Error("Access keys unavailable");
  const { keys } = await response.json();
  jwks.set(issuer, { keys, until: Date.now() + 300000 });
  return keys;
}

async function verifiedAccess(request, env) {
  const assertion = request.headers.get("Cf-Access-Jwt-Assertion");
  if (!assertion || assertion.length > 16384) return false;
  const [head, body, signature, ...extra] = assertion.split(".");
  if (!head || !body || !signature || extra.length) return false;
  try {
    const issuer = new URL(env.CF_ACCESS_TEAM_DOMAIN).origin;
    if (!/^https:\/\/[a-zA-Z0-9-]+\.cloudflareaccess\.com$/.test(issuer)) return false;
    const decoder = new TextDecoder();
    const header = JSON.parse(decoder.decode(decode(head)));
    const claims = JSON.parse(decoder.decode(decode(body)));
    const now = Date.now() / 1000;
    if (header.alg !== "RS256" || typeof header.kid !== "string" || claims.iss !== issuer ||
        typeof claims.exp !== "number" || claims.exp <= now || (claims.nbf ?? 0) > now ||
        !Array.isArray(claims.aud) || !claims.aud.includes(env.CF_ACCESS_AUD)) return false;
    let item = (await keysFor(issuer)).find((key) => key.kid === header.kid);
    if (!item) {
      jwks.delete(issuer);
      item = (await keysFor(issuer)).find((key) => key.kid === header.kid);
    }
    if (!item) return false;
    const key = await crypto.subtle.importKey("jwk", item, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
    return await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, decode(signature), new TextEncoder().encode(`${head}.${body}`));
  } catch {
    return false;
  }
}

export async function proxyOracle({ request, env }) {
  if (!env.BACKEND_ORIGIN || !env.ORIGIN_ACCESS_CLIENT_ID || !env.ORIGIN_ACCESS_CLIENT_SECRET || !env.REEL_ORIGIN_SECRET) {
    return new Response("The reel origin has not been configured.", { status: 503 });
  }
  const accessEnabled = Boolean(env.CF_ACCESS_TEAM_DOMAIN || env.CF_ACCESS_AUD);
  if (accessEnabled) {
    if (!env.CF_ACCESS_TEAM_DOMAIN || !env.CF_ACCESS_AUD) {
      return new Response("The reel origin has not been configured.", { status: 503 });
    }
    if (!(await verifiedAccess(request, env))) return new Response("Sign in to access the studio.", { status: 401 });
  }
  const incoming = new URL(request.url);
  if (!["GET", "HEAD"].includes(request.method) && request.headers.get("Origin") !== incoming.origin) {
    return new Response("Invalid request origin.", { status: 403 });
  }
  let target;
  try {
    target = new URL(env.BACKEND_ORIGIN);
    if (target.protocol !== "https:" || target.username || target.password || target.origin === incoming.origin) {
      throw new Error("Invalid origin");
    }
    target.pathname = incoming.pathname;
    target.search = incoming.search;
  } catch {
    return new Response("The reel origin has not been configured.", { status: 503 });
  }
  const headers = new Headers();
  for (const name of FORWARDED) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  headers.set("CF-Access-Client-Id", env.ORIGIN_ACCESS_CLIENT_ID);
  headers.set("CF-Access-Client-Secret", env.ORIGIN_ACCESS_CLIENT_SECRET);
  headers.set("X-Reel-Origin-Secret", env.REEL_ORIGIN_SECRET);
  const clientIp = request.headers.get("CF-Connecting-IP");
  if (clientIp) headers.set("X-Reel-Client-Ip", clientIp);
  const assertion = request.headers.get("Cf-Access-Jwt-Assertion");
  if (accessEnabled && assertion) headers.set("X-Reel-Dashboard-Assertion", assertion);
  try {
    const upstream = await fetch(target, {
      method: request.method, headers, body: request.body, redirect: "manual", cache: "no-store",
    });
    if (upstream.status >= 300 && upstream.status < 400 && upstream.status !== 304) {
      return new Response("Unexpected redirect from the reel origin.", { status: 502 });
    }
    const response = new Response(upstream.body, upstream);
    response.headers.delete("Set-Cookie");
    const streaming = upstream.headers.get("content-type")?.startsWith("text/event-stream");
    response.headers.set("Cache-Control", streaming ? "private, no-store, no-transform" : "private, no-store");
    return response;
  } catch {
    return new Response("The reel origin is unavailable.", { status: 502 });
  }
}
