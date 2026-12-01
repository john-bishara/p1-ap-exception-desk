// Runtime proxy: /api/* -> backend. API_URL is read per request (compose: http://api:8001,
// demo-local: http://127.0.0.1:8001), never baked in at build time. Only the fixed backend is reachable.
//
// Security (docs/SECURITY.md):
// - Host allowlist (DNS-rebinding guard): only localhost:3001 / 127.0.0.1:3001 by default (UI_ALLOWED_HOSTS).
// - Approval tokens and draft edits: the backend accepts them only with the per-install UI secret. This proxy
//   adds the secret ONLY to requests that look like same-origin browser clicks (POST /api/approval-tokens,
//   PUT /api/drafts/{id}). Those headers can be forged by any local process: a local-demo guard, not auth.
import { readFileSync } from "node:fs";
import { NextRequest } from "next/server";
import { allowedHosts, isSameOriginClick, needsUiSecret } from "@/lib/proxy-guard";

export const dynamic = "force-dynamic";

const MAX_BODY = 1_000_000;
const FORWARD_REQ = ["content-type", "x-approval-token"];
const FORWARD_RES = ["content-type", "content-disposition", "x-booking-lines", "x-format-note"];

function backend(): string {
  return (process.env.API_URL ?? "http://localhost:8001").replace(/\/+$/, "");
}

function uiSecret(): string | null {
  const file = process.env.APDESK_UI_SECRET_FILE;
  if (!file) return null;
  try {
    return readFileSync(file, "utf-8").trim() || null;
  } catch {
    return null;
  }
}

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }): Promise<Response> {
  const hosts = allowedHosts();
  const host = (req.headers.get("host") ?? "").toLowerCase();
  if (!hosts.includes(host)) {
    return Response.json({ detail: "host not allowed" }, { status: 400 });
  }
  const { path } = await ctx.params;
  if (path.some((p) => p === ".." || p === "." || p.includes("/") || p.includes("\\"))) {
    return Response.json({ detail: "invalid path" }, { status: 400 });
  }
  const url = `${backend()}/api/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;
  const headers = new Headers();
  for (const h of FORWARD_REQ) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  if (needsUiSecret(req.method, path)) {
    const secret = uiSecret();
    if (!secret || !isSameOriginClick(req.headers, hosts)) {
      return Response.json({ detail: "only clicks in this UI may do this" }, { status: 403 });
    }
    headers.set("x-desk-ui-secret", secret);
  }
  const init: RequestInit = { method: req.method, headers, cache: "no-store", redirect: "manual" };
  if (req.method !== "GET" && req.method !== "HEAD") {
    const body = await req.arrayBuffer();
    if (body.byteLength > MAX_BODY) return Response.json({ detail: "request body too large" }, { status: 413 });
    init.body = body;
  }
  let upstream: Response;
  try {
    upstream = await fetch(url, init);
  } catch {
    return Response.json({ detail: "backend unreachable" }, { status: 502 });
  }
  const out = new Headers();
  for (const h of FORWARD_RES) {
    const v = upstream.headers.get(h);
    if (v) out.set(h, v);
  }
  return new Response(await upstream.arrayBuffer(), { status: upstream.status, headers: out });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
