"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { formatWhen } from "@/lib/time";

type Step = { role: string | null; text: string; at: string | null };

// Who did what for this candidate, labelled by role. compact: the last few steps on one line (board cards).
// refreshKey: anything that changes when the card's server data changes, so router.refresh() refetches the trail.
export function WorkTrail({ applicationId, compact = false, refreshKey }: { applicationId: string; compact?: boolean; refreshKey?: string }) {
  const [steps, setSteps] = useState<Step[] | null>(null);
  useEffect(() => {
    api<{ steps: Step[] }>(`/applications/${applicationId}/trail`).then((r) => setSteps(r.steps), () => setSteps(null));
  }, [applicationId, refreshKey]);
  if (!steps || steps.length === 0) return null;

  if (compact) {
    const shown = steps.slice(-4);
    return (
      <p className="text-xs muted break-words leading-relaxed">
        <span className="sr-only">Jejak kerja: </span>
        {shown.map((s, i) => (
          <span key={i}>
            {i > 0 && <span aria-hidden="true"> → </span>}
            {s.role && <strong className="font-semibold text-[color:var(--ink-2)]">{s.role}: </strong>}
            {s.text}
          </span>
        ))}
      </p>
    );
  }
  return (
    <ol className="flex flex-col gap-3 border-l rule ml-1 pl-4" aria-label="Jejak kerja">
      {steps.map((s, i) => (
        <li key={i} className="relative">
          <span className="absolute -left-[21px] top-2 w-2 h-2 rounded-full bg-[color:var(--teal)]" aria-hidden="true" />
          <p className="break-words"><span className="font-semibold">{s.role ?? "Sekarang"}</span> {s.text}</p>
          {s.at && <p className="muted num text-xs">{formatWhen(s.at)}</p>}
        </li>
      ))}
    </ol>
  );
}
