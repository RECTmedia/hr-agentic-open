import type { Evaluation, QualificationGap } from "@/lib/assessment";

// Shape of applications.screen as written by the screening pipeline.
export type Result = { item_id: string; status: "met" | "partly" | "not_met" | "unknown" | (string & {}); evidence?: string };
export type Screen = {
  results?: Result[];
  contact?: { name?: string | null };
  evaluation?: Evaluation | null; // absent on legacy screens without part evaluation
  qualification_gaps?: QualificationGap[];
};

// "Andi Pratama" → "AP". Anonymised names like "Kandidat 12" show their number, so avatars don't collide.
export const initials = (name: string) => {
  const words = name.split(/\s+/).filter(Boolean);
  const last = words.at(-1) ?? "";
  if (words.length > 1 && /^\d{1,3}$/.test(last)) return last;
  return words.slice(0, 2).map((w) => w[0]!.toUpperCase()).join("") || "?";
};

// People who share an email share one candidate row, so the name this CV gave comes first.
export const displayName = (screen: unknown, candidateName: string | null | undefined, filename: string) =>
  (screen as Screen | null)?.contact?.name?.trim() || candidateName?.trim() || filename;
