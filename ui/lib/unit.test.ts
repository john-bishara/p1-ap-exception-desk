// UI unit tests on Node's built-in test runner (vitest's native rollup binary is blocked by
// Windows Application Control on the build machine; see ARCHITECTURE.md Decisions).
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { draftCanonical, draftFingerprint } from "./fingerprint.ts";
import { allowedHosts, isSameOriginClick, needsUiSecret } from "./proxy-guard.ts";
import { DIFF_KIND_TEXT, diffKindText, fileErrorSummary, modeBadgeText } from "./labels.ts";
import { ROI_DEFAULTS, monthlySaving } from "./roi.ts";

const close = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

describe("ROI", () => {
  it("defaults give about 225 EUR per month", () => close(monthlySaving(ROI_DEFAULTS), 225));
  it("updates with the exception rate", () => close(monthlySaving({ ...ROI_DEFAULTS, exceptionRate: 0.3 }), 450));
  it("rejects negative or non-numeric input", () => {
    assert.equal(monthlySaving({ ...ROI_DEFAULTS, invoicesPerMonth: -1 }), 0);
    assert.equal(monthlySaving({ ...ROI_DEFAULTS, loadedHourlyCost: Number.NaN }), 0);
  });
});

describe("proxy guard", () => {
  const hosts = allowedHosts();
  it("allows only local UI hosts by default", () => assert.deepEqual(hosts, ["localhost:3001", "127.0.0.1:3001"]));
  it("accepts a same-origin click", () => {
    const h = new Headers({ "sec-fetch-site": "same-origin", origin: "http://localhost:3001" });
    assert.equal(isSameOriginClick(h, hosts), true);
  });
  it("rejects cross-site, foreign origins and missing headers", () => {
    assert.equal(isSameOriginClick(new Headers({ "sec-fetch-site": "cross-site", origin: "http://localhost:3001" }), hosts), false);
    assert.equal(isSameOriginClick(new Headers({ "sec-fetch-site": "same-origin", origin: "http://evil.example" }), hosts), false);
    assert.equal(isSameOriginClick(new Headers(), hosts), false);
  });
});

describe("diff kinds", () => {
  it("has a label for unit and currency variances", () => {
    assert.equal(diffKindText("unit"), "Unit differs from the order");
    assert.equal(diffKindText("currency"), "Currency differs from the order");
  });
  it("every label is non-empty", () => {
    for (const v of Object.values(DIFF_KIND_TEXT)) assert.ok(v.length > 0);
  });
});

describe("file errors", () => {
  it("says nothing when every file was read", () => assert.equal(fileErrorSummary([]), ""));
  it("names how many files are missing from the queue", () => {
    const e = { batch: "demo", file: "x.xml", error: "InvoiceParseError" };
    assert.equal(fileErrorSummary([e]), "1 file could not be processed and is not in the queue.");
    assert.equal(fileErrorSummary([e, e]), "2 files could not be processed and are not in the queue.");
  });
});

describe("mode badge", () => {
  it("names all three modes", () => {
    assert.equal(modeBadgeText("offline"), "OFFLINE (recorded AI)");
    assert.equal(modeBadgeText("live"), "LIVE (Claude API)");
    assert.equal(modeBadgeText("claude-cli"), "LOCAL TEST (Claude Code CLI)");
  });
});

describe("draft fingerprint", () => {
  // Same vector as api/tests/test_review2.py (FP_VECTOR): recipient null, umlauts, newline in the body.
  it("matches the backend hash", async () => {
    assert.equal(draftCanonical(null, "Rückfrage", "Zeile 1\nZeile 2"), "\nRückfrage\nZeile 1\nZeile 2");
    assert.equal(
      await draftFingerprint(null, "Rückfrage", "Zeile 1\nZeile 2"),
      "9270f8b30ca2b7cf4ff1ab99c08831151a20aedb6d35febba182f95c042965cb", // pragma: allowlist secret
    );
  });
  it("changes when the body changes", async () => {
    assert.notEqual(await draftFingerprint("a@b.example", "S", "x"), await draftFingerprint("a@b.example", "S", "y"));
  });
});

describe("UI secret routes", () => {
  it("covers token issue and draft edits only", () => {
    assert.equal(needsUiSecret("POST", ["approval-tokens"]), true);
    assert.equal(needsUiSecret("PUT", ["drafts", "DR-1"]), true);
    assert.equal(needsUiSecret("POST", ["drafts", "DR-1", "approve"]), false);
    assert.equal(needsUiSecret("GET", ["approval-tokens"]), false);
  });
});
