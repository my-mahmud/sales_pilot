/** How many months of an annual plan are effectively free compared to paying monthly — derived from the actual prices, never hardcoded. Returns 0 when annual isn't cheaper. */
export function annualSavingsMonths(priceMonthly: number, priceAnnual: number): number {
  if (priceMonthly <= 0) return 0;
  const savings = priceMonthly * 12 - priceAnnual;
  return Math.max(Math.round(savings / priceMonthly), 0);
}
