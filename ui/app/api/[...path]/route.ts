// Runtime proxy: /api/* -> backend. API_URL is read per request (compose: http://api:8001,
// demo-local: http://127.0.0.1:8001), never baked in at build time. Only the fixed backend is reachable.
import { NextRequest } from "next/server";

export const dynamic = "force-dynamic";

const FORWARD_REQ = ["content-type", "x-approval-token"];
const FORWARD_RES = ["content-type", "content-disposition", "x-booking-lines", "x-format-note"];

function backend(): string {
  return (process.env.API_URL ?? "http://localhost:8001").replace(/\/+$/, "");
}

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }): Promise<Response> {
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
  const init: RequestInit = { method: req.method, headers, cache: "no-store", redirect: "manual" };
  if (req.method !== "GET" && req.method !== "HEAD") init.body = await req.arrayBuffer();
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
