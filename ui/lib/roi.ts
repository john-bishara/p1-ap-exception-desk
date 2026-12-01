// ROI hypothesis (Part G): monthly_saving = invoices × exception_rate × minutes_saved / 60 × hourly_cost.
export type RoiInputs = {
  invoicesPerMonth: number;
  exceptionRate: number; // 0..1
  minutesSavedPerException: number;
  loadedHourlyCost: number; // EUR
};

export const ROI_DEFAULTS: RoiInputs = {
  invoicesPerMonth: 100,
  exceptionRate: 0.15,
  minutesSavedPerException: 20,
  loadedHourlyCost: 45,
};

export function monthlySaving(i: RoiInputs): number {
  const values = [i.invoicesPerMonth, i.exceptionRate, i.minutesSavedPerException, i.loadedHourlyCost];
  if (values.some((v) => !Number.isFinite(v) || v < 0)) return 0;
  return (i.invoicesPerMonth * i.exceptionRate * i.minutesSavedPerException * i.loadedHourlyCost) / 60;
}

export function formatEur(value: number): string {
  return new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR", maximumFractionDigits: 0 }).format(
    value,
  );
}
