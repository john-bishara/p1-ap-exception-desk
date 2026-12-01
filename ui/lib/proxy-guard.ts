// Host allowlist + same-origin click check used by the /api proxy (see docs/SECURITY.md).

export function allowedHosts(): string[] {
  return (process.env.UI_ALLOWED_HOSTS ?? "localhost:3001,127.0.0.1:3001")
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter(Boolean);
}

export function isSameOriginClick(headers: Headers, hosts: string[]): boolean {
  const site = headers.get("sec-fetch-site");
  const origin = headers.get("origin");
  if (site !== "same-origin" || !origin) return false;
  try {
    return hosts.includes(new URL(origin).host.toLowerCase());
  } catch {
    return false;
  }
}
