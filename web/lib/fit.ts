// Mirrors api/app/fit.py so the board can show the "Fit 100%" card; the API re-checks before it approves.
export const MISSED: Record<string, string> = {
  lane: "CV bukan Rekomendasi kuat",
  interest: "Minat belum dikonfirmasi",
  salary_unclear: "Ekspektasi gaji belum berupa angka jelas",
  salary_above_range: "Ekspektasi gaji di atas rentang lowongan",
  conflicts: "Jawaban berbeda dari data lowongan",
  wants_hr: "Minta bicara dengan HR",
  job_salary: "Lowongan belum punya gaji tertinggi",
  job_location: "Lowongan belum punya lokasi",
};

export type FitInput = {
  lane: string | null;
  interest: boolean | null;
  salaryMin: number | null;
  salaryKind: string | null;
  conflicts: string[];
  wantsHr: boolean;
  jobSalaryMax: number | null;
  jobLocation: string | null;
  jobLink: string | null;
};

export function fitMissed(f: FitInput): string[] {
  const out: string[] = [];
  if (f.lane !== "rekomendasi_kuat") out.push("lane");
  if (f.interest !== true) out.push("interest");
  if (f.salaryMin === null || !["exact", "range"].includes(f.salaryKind ?? "")) out.push("salary_unclear");
  else if (f.jobSalaryMax !== null && f.salaryMin > f.jobSalaryMax) out.push("salary_above_range");
  if (f.conflicts.some((c) => c !== "salary_above_range")) out.push("conflicts"); // the salary is judged above, not twice
  if (f.wantsHr) out.push("wants_hr");
  if (f.jobSalaryMax === null) out.push("job_salary");
  if (!f.jobLocation?.trim()) out.push("job_location");
  return out;
}
