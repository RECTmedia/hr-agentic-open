"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { DEFAULT_WEIGHTS, PARTS, SENIORITY_LABEL, type Seniority, type Weights } from "@/lib/assessment";

export type Scoring = { seniority: Seniority | null; weights: Weights | null; contact_min_score: number; contact_min_coverage: number };

// Seniority, part weights and the two cut-offs for automatic contact. Saving re-scores the job's candidates by code.
export function ScoringDialog({ jobId, current }: { jobId: string; current: Scoring }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [seniority, setSeniority] = useState<Seniority>(current.seniority ?? "mid");
  const [weights, setWeights] = useState<Weights>(current.weights ?? DEFAULT_WEIGHTS[current.seniority ?? "mid"]);
  const [custom, setCustom] = useState(current.weights !== null);
  const [minScore, setMinScore] = useState(current.contact_min_score);
  const [minCoverage, setMinCoverage] = useState(current.contact_min_coverage);
  const total = PARTS.reduce((n, p) => n + weights[p.key], 0);
  const num = (v: string) => Math.min(100, Math.max(0, parseInt(v, 10) || 0));

  function pickSeniority(s: Seniority) {
    setSeniority(s);
    setWeights(DEFAULT_WEIGHTS[s]);
    setCustom(false);
  }

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api(`/jobs/${jobId}/scoring`, {
        method: "PUT",
        body: JSON.stringify({ seniority, weights: custom ? weights : null, contact_min_score: minScore, contact_min_coverage: minCoverage }),
      });
      router.refresh();
      setOpen(false);
    } catch (e) {
      setError(apiMessage(e));
    }
    setBusy(false);
  }

  return (
    <Dialog open={open} onOpenChange={(n) => !busy && setOpen(n)}>
      <DialogTrigger render={<button type="button" className="btn btn-ghost" />}>
        <span className="ms sm" aria-hidden="true">{current.seniority ? "edit" : "add"}</span>
        {current.seniority ? "Ubah" : "Pilih level senioritas"}
        {current.seniority && <span className="sr-only"> penilaian kandidat</span>}
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="text-lg font-bold">Penilaian kandidat</DialogTitle>
          <DialogDescription>Skor semua kandidat lowongan ini dihitung ulang dengan bobot baru, tanpa menilai ulang CV.</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => { e.preventDefault(); save(); }} noValidate className="flex flex-col gap-4">
          <label className="flex flex-col gap-1 text-sm font-semibold">
            Level senioritas
            <select className="field" value={seniority} onChange={(e) => pickSeniority(e.target.value as Seniority)}>
              {(Object.keys(SENIORITY_LABEL) as Seniority[]).map((s) => <option key={s} value={s}>{SENIORITY_LABEL[s]}</option>)}
            </select>
          </label>
          <fieldset className="flex flex-col gap-2">
            <legend className="text-sm font-semibold mb-1">Bobot per bagian (%)</legend>
            {PARTS.map((p) => (
              <label key={p.key} className="flex items-center justify-between gap-3 text-sm">
                {p.label}
                <input type="number" min={0} max={100} className="field num text-center" style={{ width: 72, padding: 4 }}
                  value={weights[p.key]} onChange={(e) => { setWeights({ ...weights, [p.key]: num(e.target.value) }); setCustom(true); }} />
              </label>
            ))}
            <p className={`text-sm num ${total === 100 ? "muted" : "text-clay font-semibold"}`} aria-live="polite">
              Total {total}%{total !== 100 && " · harus 100%"}
            </p>
            {custom && (
              <button type="button" className="btn btn-text self-start" style={{ paddingLeft: 0 }} onClick={() => pickSeniority(seniority)}>
                Pakai bobot bawaan {SENIORITY_LABEL[seniority]}
              </button>
            )}
          </fieldset>
          <fieldset className="flex flex-col gap-2">
            <legend className="text-sm font-semibold mb-1">Kandidat Perlu dicek dihubungi otomatis bila</legend>
            <label className="flex items-center justify-between gap-3 text-sm">
              Skor minimal
              <input type="number" min={0} max={100} className="field num text-center" style={{ width: 72, padding: 4 }} value={minScore} onChange={(e) => setMinScore(num(e.target.value))} />
            </label>
            <label className="flex items-center justify-between gap-3 text-sm">
              Bobot dinilai minimal (%)
              <input type="number" min={0} max={100} className="field num text-center" style={{ width: 72, padding: 4 }} value={minCoverage} onChange={(e) => setMinCoverage(num(e.target.value))} />
            </label>
          </fieldset>
          {error && <p role="alert" className="text-sm text-clay">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setOpen(false)}>Batal</button>
            <button type="submit" className="btn btn-primary" disabled={busy || total !== 100}>{busy ? "Menyimpan…" : "Simpan"}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
