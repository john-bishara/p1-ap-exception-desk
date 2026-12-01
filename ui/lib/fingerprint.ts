// Hash of the draft text the UI displays when the human clicks Approve. The backend issues an approve token
// only if the stored draft still has this hash (api/src/apdesk/desk.py: draft_fingerprint), so an edit made
// by anything else between display and click cannot be approved unseen.

export function draftCanonical(recipient: string | null, subject: string, body: string): string {
  return `${recipient ?? ""}\n${subject}\n${body}`;
}

export async function draftFingerprint(recipient: string | null, subject: string, body: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(draftCanonical(recipient, subject, body)));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}
