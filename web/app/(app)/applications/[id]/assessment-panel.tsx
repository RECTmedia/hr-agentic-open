import { AiLabel } from "@/components/ai-label";
import { Evidence } from "@/components/evidence";
import { ELIGIBILITY, EXPERIENCE_STATE, PARTS, type Weights } from "@/lib/assessment";
import type { Screen } from "@/lib/screen";

type Props = {
  screen: Screen | null;
  weights: Weights;
  overall: number | null;
  coverage: number | null;
  eligibility: string | null;
  held: string | null;
  suggestion: string | null;
};

const panel = "card p-5 flex flex-col gap-3 min-w-0";
const h3 = "text-sm font-semibold";

// The five separately scored parts, the Mandatory gate and the evidence behind each score. Material for HR only.
export function AssessmentPanel({ screen, weights, overall, coverage, eligibility, held, suggestion }: Props) {
  const ev = screen?.evaluation;
  const gaps = screen?.qualification_gaps ?? [];
  const elig = ELIGIBILITY[eligibility as keyof typeof ELIGIBILITY];
  return (
    <section aria-labelledby="assessment" className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="assessment" className="flex items-center gap-2 text-lg font-semibold"><span className="ms text-teal" aria-hidden="true">insights</span>Penilaian</h2>
        <AiLabel>Dinilai AI</AiLabel>
      </div>
      {!ev ? (
        <p className="text-sm muted">Dinilai sebelum penilaian terpisah. Pilih “Nilai ulang CV” untuk skor per bagian.</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            {elig && <span className={`chip ${elig.cls}`}>{elig.label}</span>}
            <span className="text-sm num">
              Skor <strong className="text-lg">{overall ?? "–"}</strong>{overall !== null && "/100"}
              {coverage !== null && <span className="muted"> · bobot dinilai {coverage}%</span>}
            </span>
            {ev.potential === "high" && <span className="chip chip-teal"><span className="ms sm" aria-hidden="true">trending_up</span>Potensi tinggi</span>}
          </div>

          {held && (
            <p className="flex items-start gap-1.5 rounded-md px-2 py-1.5 text-sm bg-[color:var(--sunk)]">
              <span className="ms sm mt-0.5" aria-hidden="true">pan_tool</span>
              <span>Tidak dihubungi otomatis: {held}</span>
            </p>
          )}
          <ul className="flex flex-col divide-y divide-[color:var(--line)]">
            {PARTS.map((p) => {
              const s = ev.parts.find((x) => x.part === p.key);
              const score = s?.score ?? null;
              return (
                <li key={p.key} className="py-2.5 flex flex-col gap-1 min-w-0">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                    <span className="font-medium">{p.label} <span className="text-sm muted num">· bobot {weights[p.key]}%</span></span>
                    <span className="num">{score !== null ? <><strong>{score}</strong>/5</> : <span className="muted">Belum dinilai</span>}</span>
                  </div>
                  {p.key === "experience" && <p className="text-sm muted">{EXPERIENCE_STATE[ev.experience_state] ?? ev.experience_state}</p>}
                  {s?.reason && <p className="text-sm break-words">{s.reason}</p>}
                  {(s?.evidence ?? []).filter((q) => q.trim()).slice(0, 2).map((q, n) => <p key={n} className="text-sm break-words"><Evidence quote={q} /></p>)}
                </li>
              );
            })}
          </ul>
          <p className="sunk border rule px-3 py-2 text-sm muted">“Belum dinilai” berarti CV tidak memberi bukti, bukan nilai rendah. Bagian berbobot 0% tidak dihitung.</p>

          {gaps.length > 0 && (
            <div className="flex flex-col gap-1">
              <h3 className={h3}>Kekurangan syarat wajib</h3>
              <ul className="text-sm list-disc pl-5 flex flex-col gap-0.5">
                {gaps.map((g) => <li key={g.item_id} className="break-words">{g.text}{g.note && <span className="muted"> · {g.note}</span>}</li>)}
              </ul>
            </div>
          )}
          {ev.strengths.length > 0 && (
            <div className="flex flex-col gap-1">
              <h3 className={h3}>Kekuatan</h3>
              <ul className="text-sm list-disc pl-5">{ev.strengths.map((t, n) => <li key={n} className="break-words">{t}</li>)}</ul>
            </div>
          )}
          {ev.development_areas.length > 0 && (
            <div className="flex flex-col gap-1">
              <h3 className={h3}>Area pengembangan</h3>
              <ul className="text-sm list-disc pl-5">{ev.development_areas.map((t, n) => <li key={n} className="break-words">{t}</li>)}</ul>
            </div>
          )}
          {ev.potential_reason && <p className="text-sm"><span className="font-semibold">Potensi: </span>{ev.potential_reason}</p>}
          {suggestion && <p className="text-sm"><span className="font-semibold">Saran AI: </span>{suggestion}</p>}
        </>
      )}
      <p className="text-xs muted">Bahan pertimbangan HR, bukan keputusan perekrutan.</p>
    </section>
  );
}
