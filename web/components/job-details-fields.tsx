import { MAX_SALARY, parseRupiah, rupiah } from "@/lib/money";

export type JobDetails = {
  salary_min: number | null;
  salary_max: number | null;
  show_salary: boolean;
  location: string | null;
  work_schedule: string | null;
};

/** The details from a form that renders JobDetailsFields. */
export function readJobDetails(f: FormData): JobDetails {
  return {
    salary_min: parseRupiah(f.get("salary_min")),
    salary_max: parseRupiah(f.get("salary_max")),
    show_salary: f.get("show_salary") === "on",
    location: String(f.get("location") ?? "").trim() || null,
    work_schedule: String(f.get("work_schedule") ?? "").trim() || null,
  };
}

/** What is wrong with these details, or null. The API checks the same; this says it in words before sending. */
export function detailsError(d: JobDetails): string | null {
  const amounts = [d.salary_min, d.salary_max];
  if (amounts.some((n) => n !== null && Number.isNaN(n))) return "Tulis setiap gaji sebagai jumlah penuh dalam rupiah, misalnya 4.500.000.";
  if (amounts.some((n) => n !== null && n > MAX_SALARY)) return "Gaji bulanan paling banyak Rp 1.000.000.000.";
  if (d.salary_min !== null && d.salary_max !== null && d.salary_min > d.salary_max) return "Gaji terendah lebih besar dari gaji tertinggi.";
  return null;
}

// Pay, place and hours: never scored, the candidate confirms them. Uncontrolled, read with readJobDetails.
export function JobDetailsFields({ value, readOnly = false }: { value?: Partial<JobDetails> | null; readOnly?: boolean }) {
  const money = (n: number | null | undefined) => (n == null ? "" : rupiah(n).replace(/^Rp\s?/, ""));
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <div className="flex flex-col gap-1.5">
        <label htmlFor="salary_min">Gaji bulanan terendah (Rp)</label>
        <input id="salary_min" name="salary_min" inputMode="numeric" autoComplete="off" className="field num" defaultValue={money(value?.salary_min)} readOnly={readOnly} placeholder="4.500.000" />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="salary_max">Gaji bulanan tertinggi (Rp)</label>
        <input id="salary_max" name="salary_max" inputMode="numeric" autoComplete="off" className="field num" defaultValue={money(value?.salary_max)} readOnly={readOnly} placeholder="5.500.000" />
      </div>
      <label className="sm:col-span-2 flex items-start gap-2 min-h-11 sm:min-h-0 cursor-pointer">
        <input type="checkbox" name="show_salary" className="mt-1 shrink-0" defaultChecked={value?.show_salary ?? false} disabled={readOnly} />
        <span>Tampilkan rentang ini ke kandidat di formulir konfirmasi mereka</span>
      </label>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="location">Lokasi</label>
        <input id="location" name="location" maxLength={200} autoComplete="off" className="field" defaultValue={value?.location ?? ""} readOnly={readOnly} placeholder="Bekasi" />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="work_schedule">Jadwal kerja</label>
        <input id="work_schedule" name="work_schedule" maxLength={500} autoComplete="off" className="field" defaultValue={value?.work_schedule ?? ""} readOnly={readOnly} placeholder="Senin–Sabtu, 08.00–17.00" />
      </div>
    </div>
  );
}
