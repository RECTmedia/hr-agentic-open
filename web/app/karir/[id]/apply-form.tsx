"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { salaryRange } from "@/lib/money";
import { Brand, Fact, NextSteps, Result } from "../parts";
import { API, type PublicJob } from "../types";

type Phase = "loading" | "form" | "gone" | "error" | "sent" | "duplicate";
type Field = "name" | "email" | "phone" | "cv" | "consent" | "form";
type Errors = Partial<Record<Field, string>>;

const MAX_BYTES = 10 * 1024 * 1024;
const CV_TYPES = ["application/pdf", "image/png", "image/jpeg", "image/webp"];

/** Why this file can't be sent, or null when it can. */
function cvProblem(f: File): string | null {
  if (!CV_TYPES.includes(f.type)) return "CV harus berupa PDF atau foto (JPG, PNG, WEBP).";
  if (f.size > MAX_BYTES) return "Ukuran CV lebih dari 10 MB. Kecilkan file atau unggah PDF.";
  return null;
}

const others = <Link href="/karir" className="btn btn-text">Lihat lowongan lain</Link>;

export function ApplyForm({ jobId }: { jobId: string }) {
  const [phase, setPhase] = useState<Phase>("loading");
  const [job, setJob] = useState<PublicJob | null>(null);
  const [company, setCompany] = useState<string | null>(null);
  const [logo, setLogo] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [emailAddr, setEmailAddr] = useState("");
  const [phone, setPhone] = useState("");
  const [cv, setCv] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [busy, setBusy] = useState(false);
  const trap = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = await fetch(`${API}/public/jobs/${encodeURIComponent(jobId)}`);
        if (!live) return;
        if (res.status === 404 || res.status === 422) return setPhase("gone");
        if (!res.ok) return setPhase("error");
        const d = await res.json();
        setJob(d.job);
        setCompany(d.company);
        setLogo(d.logo ?? null);
        setPhase("form");
      } catch {
        if (live) setPhase("error");
      }
    })();
    return () => { live = false; };
  }, [jobId]);

  useEffect(() => {
    // A result replaces the form: move focus to its heading so it is read out.
    if (phase !== "form" && phase !== "loading") document.getElementById("msg")?.focus();
  }, [phase]);

  function check(): Errors {
    const next: Errors = {};
    if (!name.trim()) next.name = "Isi nama lengkap Anda.";
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(emailAddr.trim())) next.email = "Isi alamat email yang benar, misalnya nama@gmail.com.";
    if (phone.replace(/\D/g, "").length < 9) next.phone = "Isi nomor WhatsApp, misalnya 0812 3456 7890.";
    const bad = cv ? cvProblem(cv) : "Unggah CV Anda (PDF atau foto).";
    if (bad) next.cv = bad;
    if (!consent) next.consent = "Centang persetujuan agar lamaran bisa kami proses.";
    return next;
  }

  function showErrors(next: Errors) {
    flushSync(() => setErrors(next)); // render the aria-invalid fields before moving focus to the first one
    const first = (["name", "email", "phone", "cv", "consent"] as const).find((k) => next[k]);
    if (first) document.getElementById(first)?.focus();
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    const next = check();
    if (Object.keys(next).length) return showErrors(next);
    const body = new FormData();
    body.set("name", name.trim());
    body.set("email", emailAddr.trim());
    body.set("phone", phone.trim());
    body.set("consent", "true");
    body.set("ref_code", trap.current?.value ?? "");
    body.set("cv", cv!);
    setBusy(true);
    setErrors({});
    try {
      const res = await fetch(`${API}/public/jobs/${encodeURIComponent(jobId)}/apply`, { method: "POST", body });
      if (res.status === 201) return setPhase("sent");
      const d = await res.json().catch(() => ({}));
      if (res.status === 200 && d.status === "duplicate") return setPhase("duplicate");
      if (res.status === 404) return setPhase("gone");
      if (res.status === 422 && d.errors) return showErrors(d.errors);
      if (res.status === 413 || res.status === 415) return showErrors({ cv: "CV harus berupa PDF atau foto, paling besar 10 MB." });
      setErrors({ form: typeof d.detail === "string" ? d.detail : "Lamaran belum terkirim. Coba lagi sebentar lagi." });
    } catch {
      setErrors({ form: "Lamaran belum terkirim. Periksa koneksi Anda lalu tekan Kirim lamaran lagi; isian Anda tetap ada." });
    } finally {
      setBusy(false);
    }
  }

  function pickCv(f: File | null) {
    setCv(f);
    // Say at once when the file can't be sent, instead of after "Kirim lamaran".
    setErrors((prev) => ({ ...prev, cv: (f && cvProblem(f)) || undefined }));
  }

  const field = (id: Field, hint?: string) => {
    const by = [hint, errors[id] && `${id}-error`].filter(Boolean).join(" ");
    return { "aria-invalid": errors[id] ? true : undefined, "aria-describedby": by || undefined };
  };
  const err = (id: Field) => errors[id] && <p id={`${id}-error`} role="alert" className="text-sm text-clay">{errors[id]}</p>;
  const pay = job?.salary ? salaryRange(job.salary.min, job.salary.max) : null;
  const who = company ?? "kami";
  const cvOk = cv && !errors.cv && !cvProblem(cv);
  const input = "field";
  const label = "font-semibold text-base!";

  const head = (
    <header className="flex flex-col gap-3">
      <h1 className="text-2xl font-bold tracking-tight break-words">{job ? job.title : "Lamar lowongan"}</h1>
      {job && (job.location || pay || job.work_schedule) && (
        <ul className="flex flex-col gap-2 text-lg">
          {job.location && <Fact icon="location_on"><span className="sr-only">Lokasi: </span>{job.location}</Fact>}
          {pay && <Fact icon="payments"><span className="num">Gaji: {pay} per bulan</span></Fact>}
          {job.work_schedule && <Fact icon="schedule">Jadwal kerja: {job.work_schedule}</Fact>}
        </ul>
      )}
    </header>
  );

  return (
    <main className="w-full max-w-5xl mx-auto px-4 py-6 sm:py-10 flex flex-col gap-6">
      <Brand company={company} logo={logo} back />

      {phase === "form" && job ? (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,28rem)] lg:gap-10 lg:items-start">
          <div className="flex flex-col gap-4 min-w-0">
            {head}
            {job.kualifikasi && (
              <details className="card group">
                <summary className="list-none [&::-webkit-details-marker]:hidden min-h-11 px-4 py-3 flex items-center gap-3 rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2">
                  <span className="font-semibold flex-1">Kualifikasi</span>
                  <span className="text-sm font-semibold text-teal flex items-center gap-1">
                    <span className="group-open:hidden">Lihat kualifikasi</span><span className="hidden group-open:inline">Tutup</span>
                    <span className="ms group-open:rotate-180" aria-hidden="true">expand_more</span>
                  </span>
                </summary>
                <p className="px-4 pb-4 leading-relaxed whitespace-pre-line break-words">{job.kualifikasi}</p>
              </details>
            )}
            <NextSteps />
          </div>

          <form onSubmit={submit} noValidate className="card p-4 sm:p-6 flex flex-col gap-5 lg:sticky lg:top-6" aria-labelledby="apply-title">
            <h2 id="apply-title" className="text-lg font-bold">Lamar posisi ini</h2>
            <div className="flex flex-col gap-1.5">
              <label htmlFor="name" className={label}>Nama lengkap</label>
              <input id="name" autoComplete="name" maxLength={100} className={input} value={name} onChange={(e) => setName(e.target.value)} {...field("name")} />
              {err("name")}
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="email" className={label}>Email</label>
              <input id="email" type="email" autoComplete="email" inputMode="email" maxLength={200} className={input} placeholder="nama@gmail.com" value={emailAddr} onChange={(e) => setEmailAddr(e.target.value)} {...field("email")} />
              {err("email")}
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="phone" className={label}>Nomor WhatsApp</label>
              <input id="phone" type="tel" autoComplete="tel" inputMode="tel" maxLength={30} className={`${input} num`} placeholder="0812 3456 7890" value={phone} onChange={(e) => setPhone(e.target.value)} {...field("phone", "phone-hint")} />
              <p id="phone-hint" className="text-sm muted">Kami menghubungi Anda lewat nomor ini.</p>
              {err("phone")}
            </div>

            <div className="flex flex-col gap-1.5">
              <span className={label} id="cv-label">CV</span>
              {/* The native picker's own text is in the browser's language; the labels below are the visible buttons. */}
              <input id="cv" type="file" accept="application/pdf,image/png,image/jpeg,image/webp" className="sr-only peer"
                aria-labelledby="cv-label cv-button" onChange={(e) => pickCv(e.target.files?.[0] ?? null)} {...field("cv", "cv-hint")} />
              {cv ? (
                <div className="sunk border border-[color:var(--line)] rounded-lg px-3 py-2 flex items-center gap-3 peer-focus-visible:outline-2 peer-focus-visible:outline-[color:var(--teal)]">
                  <span className="ms muted" aria-hidden="true">description</span>
                  <span className="flex-1 min-w-0 flex flex-col items-start gap-1">
                    <span id="cv-button" className="max-w-full truncate">{cv.name}</span>
                    {cvOk
                      ? <span className="chip chip-teal"><span className="ms sm" aria-hidden="true">check_circle</span>Siap dikirim</span>
                      : <span className="chip chip-clay"><span className="ms sm" aria-hidden="true">error</span>Belum bisa dikirim</span>}
                  </span>
                  <label htmlFor="cv" className="btn btn-text shrink-0">Ganti file</label>
                </div>
              ) : (
                <label htmlFor="cv" className="field flex items-center justify-center gap-2 font-semibold peer-focus-visible:outline-2 peer-focus-visible:outline-[color:var(--teal)]">
                  <span className="ms text-teal" aria-hidden="true">upload_file</span>
                  <span id="cv-button">Pilih file atau foto CV</span>
                </label>
              )}
              <p id="cv-hint" className="text-sm muted">PDF atau foto CV, paling besar 10 MB. Dari HP, Anda bisa langsung memotret CV.</p>
              {err("cv")}
            </div>

            {/* A trap only bots fill: hidden from people and screen readers. */}
            <div aria-hidden="true" className="absolute -left-[9999px] w-px h-px overflow-hidden">
              <label htmlFor="ref_code">Kode referensi</label>
              <input id="ref_code" name="ref_code" ref={trap} tabIndex={-1} autoComplete="off" />
            </div>

            <div className="flex flex-col gap-1.5">
              <label className="flex items-start gap-3 min-h-11 cursor-pointer">
                <input id="consent" type="checkbox" className="mt-1.5 size-5 shrink-0 accent-[color:var(--teal)]" checked={consent} onChange={(e) => setConsent(e.target.checked)} {...field("consent")} />
                <span className="text-base font-normal leading-relaxed">
                  Saya setuju data dan CV saya diproses oleh {who} untuk rekrutmen lowongan ini: dibaca dengan bantuan AI,
                  ditinjau tim HR, dan dihubungi lewat WhatsApp atau email.
                </span>
              </label>
              {err("consent")}
            </div>

            {errors.form && <p role="alert" className="text-sm text-clay">{errors.form}</p>}
            <button type="submit" className="btn btn-primary w-full min-h-12! text-lg!" disabled={busy}>
              <span className="ms" aria-hidden="true">send</span>{busy ? "Mengirim…" : "Kirim lamaran"}
            </button>
            <p className="text-sm muted text-center">Keputusan tetap di tangan tim HR, bukan sistem otomatis.</p>
          </form>
          <div className="flex justify-center lg:col-span-2">{others}</div>
        </div>
      ) : (
        <div className="w-full max-w-xl mx-auto flex flex-col gap-4">
          {head}
          {phase === "loading" && <p role="status" className="text-sm muted">Memuat lowongan…</p>}
          {phase === "gone" && (
            <Result icon="work_off" tone="clay" title="Lowongan ini sudah ditutup" body="Lowongan mungkin sudah terisi atau link-nya salah. Lihat lowongan lain yang masih dibuka.">
              <Link href="/karir" className="btn btn-primary w-full">Lihat lowongan lain</Link>
            </Result>
          )}
          {phase === "error" && <Result icon="cloud_off" tone="clay" title="Lowongan belum bisa dimuat" body="Periksa koneksi internet Anda, lalu muat ulang halaman ini.">{others}</Result>}
          {phase === "sent" && (
            <Result icon="task_alt" title="Lamaran Anda sudah kami terima" body={`Terima kasih. CV Anda sedang dibaca. Kalau cocok, ${who} akan menghubungi Anda lewat WhatsApp atau email.`}>
              <div className="w-full"><NextSteps plain active /></div>
              {others}
            </Result>
          )}
          {phase === "duplicate" && <Result icon="task_alt" title="Anda sudah melamar lowongan ini" body="Lamaran dengan email ini sudah kami terima sebelumnya, jadi tidak perlu dikirim lagi. Kami akan menghubungi Anda lewat WhatsApp atau email.">{others}</Result>}
        </div>
      )}
    </main>
  );
}
