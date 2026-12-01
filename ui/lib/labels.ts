// Display text for backend diff kinds. A Record keyed by the kind union makes `tsc` fail when the
// backend adds a kind the UI does not know yet.
import type { FileError, LineDiff, Mode } from "./api.ts";

export const DIFF_KIND_TEXT: Record<LineDiff["kind"], string> = {
  price: "Unit price",
  quantity: "Quantity",
  unmatched_line: "Not on order",
  line_amount: "Line amount ≠ qty × price − allowances + charges",
  supplier: "Order belongs to another supplier",
  iban: "IBAN differs from supplier master data",
  unit: "Unit differs from the order",
  currency: "Currency differs from the order",
  unknown_supplier: "Supplier not in master data",
  duplicate: "Possible duplicate invoice",
};

export function diffKindText(kind: LineDiff["kind"]): string {
  return DIFF_KIND_TEXT[kind] ?? kind;
}

// Files that could not be processed have no invoice row; the UI must still say so.
export function fileErrorSummary(errors: FileError[]): string {
  if (errors.length === 0) return "";
  const n = errors.length;
  return `${n} ${n === 1 ? "file" : "files"} could not be processed and ${n === 1 ? "is" : "are"} not in the queue.`;
}

export function modeBadgeText(mode: Mode): string {
  if (mode === "live") return "LIVE (Claude API)";
  if (mode === "claude-cli") return "LOCAL TEST (Claude Code CLI)";
  return "OFFLINE (recorded AI)";
}
