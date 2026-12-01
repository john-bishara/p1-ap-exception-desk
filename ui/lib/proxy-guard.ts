// Host allowlist + same-origin click check used by the /api proxy (see docs/SECURITY.md).
// These headers come from the client. A browser cannot forge them for another site, but any local
// process can send them, so this is a guard for a local demo, not authentication.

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

// Requests that get the per-install UI secret (only when they also look like a same-origin click):
// issuing an approval token and editing a draft.
export function needsUiSecret(method: string, path: string[]): boolean {
  if (method === "POST" && path.length === 1 && path[0] === "approval-tokens") return true;
  return method === "PUT" && path.length === 2 && path[0] === "drafts";
}
