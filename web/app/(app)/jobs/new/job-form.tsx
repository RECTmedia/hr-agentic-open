"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { AiLabel } from "@/components/ai-label";
import { ChecklistEditor, type Checklist } from "./checklist-editor";
import { JobDetailsFields, detailsError, readJobDetails, type JobDetails } from "@/components/job-details-fields";

export type Draft = { id: string; title: string; kualifikasi: string; persona: string; checklist: Checklist | null } & Partial<JobDetails>;

// The lock sits inside the label, so a screen reader reads it with the field name.
const LOCK = <span className="ms sm muted" title="Terkunci setelah draf dibuat" role="img" aria-label="(terkunci)">lock</span>;

export function JobForm({ draft }: { draft: Draft | null }) {
  const [saved, setSaved] = useState(draft);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const form = useRef<HTMLFormElement>(null);

  // Pay, place and hours stay editable on a draft; they are saved with the checklist (Simpan draf / Kunci).
  async function saveDetails(id: string) {
    const details = readJobDetails(new FormData(form.current!));
    const problem = detailsError(details);
    if (problem) throw { status: 422, detail: problem };
    await api(`/jobs/${id}/details`, { method: "PUT", body: JSON.stringify(details) });
  }

  async function generate(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const text = { title: String(f.get("title")), kualifikasi: String(f.get("kualifikasi")), persona: String(f.get("persona")) };
    const details = readJobDetails(f);
    const problem = detailsError(details);
    if (problem) return setError(problem);
    const body = { ...text, ...details };
    setGenerating(true);
    setError(null);
    try {
      const job = await api<{ id: string; checklist: Checklist }>("/jobs", { method: "POST", body: JSON.stringify(body) });
      setSaved({ ...text, ...details, id: job.id, checklist: job.checklist });
    } catch (err) {
      setError((err as { status?: number }).status === 422 ? "Periksa kolom gaji, lokasi, dan jadwal kerja." : apiMessage(err));
    }
    setGenerating(false);
  }

  // Once a job exists its text is fixed; the checklist is what changes from here.
  const fixed = saved !== null;

  return (
    <main className="max-w-7xl mx-auto w-full px-4 sm:px-6 py-8 ">
      <nav aria-label="Jejak halaman" className="text-sm muted">
        <Link href="/jobs" className="inline-flex items-center min-h-6 hover:underline">Lowongan</Link> / Lowongan baru
      </nav>
      <h1 className="mt-2 text-2xl font-bold tracking-tight">{saved ? `Lowongan baru: ${saved.title}` : "Lowongan baru"}</h1>

      <div className="mt-6 grid grid-cols-[minmax(0,1fr)] lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-6 items-start">
        <form ref={form} onSubmit={generate} aria-labelledby="step1" className="card p-6 flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <h2 id="step1" className="text-xl font-semibold">1. Tempel deskripsi lowongan</h2>
            {fixed && <span className="chip sm:ml-auto"><span className="ms sm" aria-hidden="true">lock</span>Terkunci</span>}
          </div>
          {!fixed && (
            <p id="lock-hint" className="sunk border rule px-4 py-2.5 text-sm muted">Judul, kualifikasi, dan profil akan terkunci setelah draf dibuat.</p>
          )}
          <div className="flex flex-col gap-1.5">
            <label htmlFor="title" className="flex items-center justify-between gap-1.5">Judul lowongan{fixed && LOCK}</label>
            <input id="title" name="title" className="field" required defaultValue={saved?.title} readOnly={fixed} />
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="kualifikasi" className="flex items-center justify-between gap-1.5"><span>Kualifikasi <span className="text-sm muted">(syarat dan pengalaman kerja)</span></span>{fixed && LOCK}</label>
            <textarea id="kualifikasi" name="kualifikasi" rows={7} className="field leading-relaxed" required defaultValue={saved?.kualifikasi} readOnly={fixed} />
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="persona" className="flex items-center justify-between gap-1.5"><span>Profil kandidat ideal <span className="text-sm muted">(sikap dan kebiasaan kerja)</span></span>{fixed && LOCK}</label>
            <textarea id="persona" name="persona" rows={5} className="field leading-relaxed" required defaultValue={saved?.persona} readOnly={fixed} />
          </div>
          {/* A floated legend sits inside the bordered box instead of on its edge; field labels muted, the checkbox label not. */}
          <fieldset className="min-w-0 sunk border rule p-4 [&_label[for]]:text-[color:var(--ink-2)]">
            <legend className="float-left w-full mb-3 font-semibold">Gaji, lokasi, dan jadwal kerja <span className="muted font-normal">(opsional, tidak pernah dinilai)</span></legend>
            <div className="clear-both"><JobDetailsFields value={saved} /></div>
          </fieldset>
          {error && (
            <p role="alert" className="flex items-start gap-2 text-sm rounded-lg px-3 py-2 bg-clay-tint text-clay">
              <span className="ms sm mt-0.5" aria-hidden="true">error</span>
              {error}
            </p>
          )}
          {fixed ? (
            <p className="text-sm muted">Judul, kualifikasi, dan profil terkunci setelah draf dibuat. Gaji, lokasi, dan jadwal kerja tersimpan bersama draf.</p>
          ) : (
            <div className="flex flex-col items-start gap-1.5">
              <button type="submit" className="btn btn-primary" disabled={generating} aria-describedby="lock-hint">
                <span className="ms" aria-hidden="true">auto_awesome</span>
                {generating ? "Membuat draf…" : "Buat draf & checklist"}
              </button>
            </div>
          )}
        </form>

        <section aria-labelledby="step2" className="card p-6 flex flex-col gap-5" aria-busy={generating}>
          <div className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 id="step2" className="text-xl font-semibold">2. Tinjau checklist dari AI</h2>
              <AiLabel>Saran AI</AiLabel>
            </div>
            <p className="text-sm muted">Setiap CV dinilai berdasarkan daftar ini setelah Anda menguncinya.</p>
          </div>

          {saved?.checklist ? (
            <ChecklistEditor key={saved.id} jobId={saved.id} initial={saved.checklist} beforeSave={() => saveDetails(saved.id)} />
          ) : generating ? (
            <p role="status" className="sunk p-4 text-sm">Membaca deskripsi lowongan dan menyusun checklist. Ini bisa memakan waktu sekitar satu menit.</p>
          ) : (
            <p className="sunk p-4 text-sm muted">Checklist muncul di sini setelah Anda membuatnya dari deskripsi lowongan.</p>
          )}
        </section>
      </div>
    </main>
  );
}
