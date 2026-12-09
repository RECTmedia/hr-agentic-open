const IDR = new Intl.NumberFormat("id-ID", { style: "currency", currency: "IDR", maximumFractionDigits: 0 });
export const MAX_SALARY = 1_000_000_000; // the API's cap

/** Rp 4.500.000 */
export const rupiah = (n: number) => IDR.format(n);

/**
 * A typed amount in full rupiah ("4.500.000", "Rp 4.500.000,-", "4500000") to a number; empty is null.
 * Anything else ("4,5 juta", "-500") is NaN, so the form can ask again instead of guessing.
 */
export function parseRupiah(value: FormDataEntryValue | null): number | null {
  const text = String(value ?? "").trim().replace(/^rp\.?\s*/i, "").replace(/,(-|0{1,2})$/, "").trim();
  if (!text) return null;
  if (!/^\d{1,3}(\.\d{3})*$|^\d+$/.test(text.replace(/\s/g, ""))) return NaN;
  return Number(text.replace(/\D/g, ""));
}

/** "Rp 4.500.000 – Rp 5.500.000", one end only, or null when neither is set. Words default to Indonesian. */
export function salaryRange(min: number | null, max: number | null, words = { from: "mulai", upTo: "hingga" }): string | null {
  if (min !== null && max !== null) return min === max ? rupiah(min) : `${rupiah(min)} – ${rupiah(max)}`;
  if (min !== null) return `${words.from} ${rupiah(min)}`;
  if (max !== null) return `${words.upTo} ${rupiah(max)}`;
  return null;
}

// shortcut: dev-only self-check, runs once per module load in development; move to a test runner if the web gets one
if (process.env.NODE_ENV === "development") {
  const cases: [string, number | null][] = [["4.500.000", 4500000], ["Rp 4.500.000,-", 4500000], ["4500000", 4500000], ["4.500.000,00", 4500000], ["", null]];
  for (const [input, want] of cases) console.assert(parseRupiah(input) === want, `parseRupiah(${input})`);
  for (const bad of ["4,5 juta", "-500", "4.5jt", "45.00.000"]) console.assert(Number.isNaN(parseRupiah(bad)), `parseRupiah(${bad}) should be NaN`);
}
