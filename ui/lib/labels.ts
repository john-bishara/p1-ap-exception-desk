// Display text for backend diff kinds. A Record keyed by the kind union makes `tsc` fail when the
// backend adds a kind the UI does not know yet.
import type { LineDiff } from "./api.ts";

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
};

export function diffKindText(kind: LineDiff["kind"]): string {
  return DIFF_KIND_TEXT[kind] ?? kind;
}
