"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { rupiah } from "@/lib/money";

type Cost = { total: number; per_ready: number | null; ready: number };

// What this job's AI work cost so far (every screening, brief, checklist and pick), counted by the API.
// compact: one "Biaya AI Rp…" item for the board header; the per-candidate figure moves to the title.
export function JobAiCost({ jobId, compact = false }: { jobId: string; compact?: boolean }) {
  const [cost, setCost] = useState<Cost | null>(null);
  useEffect(() => {
    api<Cost>(`/jobs/${jobId}/ai-cost`).then(setCost, () => setCost(null)); // a missing number is not worth an error
  }, [jobId]);
  if (!cost) return null;
  const perReady = cost.per_ready !== null ? `${rupiah(cost.per_ready)} per kandidat siap wawancara` : null;
  if (compact) return <span title={perReady ?? undefined}>Biaya AI {rupiah(cost.total)}</span>;
  return (
    <div className="sunk border rule px-4 py-3 num">
      <p className="flex items-center justify-between gap-3">
        <span className="muted">Biaya AI lowongan ini</span><strong>{rupiah(cost.total)}</strong>
      </p>
      {perReady && <p className="text-sm muted">{perReady}</p>}
    </div>
  );
}
