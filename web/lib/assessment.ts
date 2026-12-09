// The five parts a CV is scored on, separately. Same keys, order and default weights as api/app/ai/evaluate.py.
export const PARTS = [
  { key: "competency", label: "Kompetensi" },
  { key: "experience", label: "Pengalaman relevan" },
  { key: "ownership", label: "Ownership & otonomi" },
  { key: "leadership", label: "Kepemimpinan" },
  { key: "strategic", label: "Dampak strategis/bisnis" },
] as const;
export type PartKey = (typeof PARTS)[number]["key"];
export type Weights = Record<PartKey, number>;
export type Seniority = "junior" | "mid" | "senior" | "manager";

const w = (...v: number[]) => Object.fromEntries(PARTS.map((p, i) => [p.key, v[i]])) as Weights;
export const DEFAULT_WEIGHTS: Record<Seniority, Weights> = {
  junior: w(70, 10, 10, 0, 10),
  mid: w(60, 20, 15, 0, 5),
  senior: w(50, 25, 15, 10, 0),
  manager: w(35, 20, 15, 20, 10),
};
export const SENIORITY_LABEL: Record<Seniority, string> = { junior: "Junior", mid: "Menengah", senior: "Senior", manager: "Manajer" };

export const weightsFor = (seniority: string | null, weights: unknown): Weights =>
  (weights as Weights | null) ?? DEFAULT_WEIGHTS[(seniority as Seniority) ?? "mid"] ?? DEFAULT_WEIGHTS.mid;

export const ELIGIBILITY = {
  memenuhi: { label: "Memenuhi syarat wajib", cls: "chip-teal" },
  perlu_dicek: { label: "Syarat wajib perlu dicek", cls: "" },
  belum_memenuhi: { label: "Belum memenuhi syarat wajib", cls: "chip-clay" },
} as const;

export const EXPERIENCE_STATE: Record<string, string> = {
  relevant: "Berpengalaman relevan",
  no_experience: "Belum punya pengalaman kerja",
  no_relevant_experience: "Belum ada pengalaman yang relevan",
  no_information: "Tidak ada informasi pengalaman",
  insufficient_evidence: "Bukti pengalaman belum cukup",
};

export type PartScore = { part: PartKey; score: number | null; evidence?: string[]; reason?: string };
export type Evaluation = {
  parts: PartScore[];
  experience_state: string;
  strengths: string[];
  development_areas: string[];
  potential: "high" | "normal" | "unclear";
  potential_reason: string;
};
export type QualificationGap = { item_id: string; text: string; status: string; inferred: boolean; note: string };

// The prefix api/app/pipeline/graph.py:auto_route writes when the score gate holds a Perlu dicek candidate for HR.
export const HELD = "Tidak dihubungi otomatis: ";

export const partScore = (ev: Evaluation | null | undefined, part: PartKey) => ev?.parts?.find((p) => p.part === part)?.score ?? null;
