"use client";

import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { MAX_SALARY, parseRupiah, rupiah, salaryRange } from "@/lib/money";
import { Fact, Result } from "../../karir/parts";

type Answers = {
  interest: boolean | null;
  salary_min: number | null;
  salary_max: number | null;
  domicile: string | null;
  start_date_text: string | null;
  availability: string[] | null;
  wants_hr: boolean | null;
  note: string | null;
};
type Info = {
  status: "open" | "answered" | "done";
  first_name: string | null;
  company: string | null;
  job_title: string;
  location: string | null;
  work_schedule: string | null;
  salary: { min: number | null; max: number | null } | null;
  answers: Answers | null;
};
type Phase = "loading" | "form" | "gone" | "done" | "sent" | "withdrawn" | "error";
// Same rule as api/app/confirm.py: relative words mean nothing on HR's card a week later, unless a year is written too.
const RELATIVE = /\b(depan|besok|lusa|nanti|minggu ini|bulan ini|tahun ini|next|tomorrow)\b/i;

type Errors = Partial<Record<"interest" | "salary" | "domicile" | "start" | "form", string>>;

const API = process.env.NEXT_PUBLIC_API_URL;
const money = (n: number | null | undefined) => (n == null ? "" : rupiah(n).replace(/^Rp\s?/, ""));
// `label` is 13px/600 in theme.css (unlayered), hence the "!"; a checked option gets a 2px border, 1px less padding so nothing shifts.
const option = "flex items-start gap-3 min-h-11 rounded-lg border border-[color:var(--line)] bg-[color:var(--card)] px-3 py-2.5 cursor-pointer text-base! font-normal! has-[:checked]:border-2 has-[:checked]:px-[11px] has-[:checked]:py-[9px] has-[:checked]:border-[color:var(--teal)] has-[:checked]:bg-teal-tint has-[:checked]:font-semibold!";
const input = "field";
const label = "font-semibold text-base!";

export function ConfirmForm({ token }: { token: string }) {
  const [phase, setPhase] = useState<Phase>("loading");
  const [info, setInfo] = useState<Info | null>(null);
  const [interest, setInterest] = useState<"yes" | "no" | null>(null);
  const [salaryMin, setSalaryMin] = useState("");
  const [salaryMax, setSalaryMax] = useState("");
  const [domicile, setDomicile] = useState("");
  const [start, setStart] = useState("");
  const [slots, setSlots] = useState<string[]>([]);
  const [wantsHr, setWantsHr] = useState(false);
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState<1 | 2>(1); // 2 = check the answers, then send
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = await fetch(`${API}/confirm/${encodeURIComponent(token)}`);
        if (!live) return;
        if (res.status === 410 || res.status === 404) return setPhase("gone");
        if (!res.ok) return setPhase("error");
        const d: Info = await res.json();
        setInfo(d);
        if (d.status === "done") return setPhase("done");
        const a = d.answers;
        if (a) {
          setInterest(a.interest === false ? "no" : "yes");
          setSalaryMin(money(a.salary_min));
          setSalaryMax(money(a.salary_max));
          setDomicile(a.domicile ?? "");
          setStart(a.start_date_text ?? "");
          setSlots(a.availability ?? []);
          setWantsHr(!!a.wants_hr);
          setNote(a.note ?? "");
        }
        setPhase("form");
      } catch {
        if (live) setPhase("error");
      }
    })();
    return () => { live = false; };
  }, [token]);

  useEffect(() => {
    // A result replaces the form: move focus to its heading so it is read out.
    if (phase !== "form" && phase !== "loading") document.getElementById("msg")?.focus();
  }, [phase]);

  function goTo(next: 1 | 2) {
    flushSync(() => setStep(next));
    document.getElementById("step")?.focus(); // the page changed under the button: say where the reader is
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    const next: Errors = {};
    const min = parseRupiah(salaryMin);
    const max = parseRupiah(salaryMax);
    if (interest === null) next.interest = "Pilih salah satu.";
    if (interest === "yes") {
      if (min === null) next.salary = "Isi ekspektasi gaji per bulan, misalnya 5.000.000.";
      else if ([min, max].some((n) => n !== null && (Number.isNaN(n) || n > MAX_SALARY))) next.salary = "Tulis angka lengkap dalam rupiah, misalnya 5.000.000.";
      else if (max !== null && max < min) next.salary = "Gaji paling tinggi harus lebih besar dari gaji paling rendah.";
      if (!domicile.trim()) next.domicile = "Isi kota atau kecamatan tempat Anda tinggal.";
      if (!start.trim()) next.start = "Isi kapan Anda bisa mulai bekerja, misalnya “segera” atau “Januari 2027”.";
      else if (RELATIVE.test(start) && !/\b20\d\d\b/.test(start)) next.start = "Tulis tanggal atau bulan dan tahunnya, misalnya “Januari 2027”, bukan “bulan depan”.";
    }
    flushSync(() => setErrors(next)); // render the aria-invalid fields before moving focus to the first one
    if (Object.keys(next).length) {
      if (step === 2) flushSync(() => setStep(1));
      const first = next.interest ? "input[name=interest]" : "input[aria-invalid=true], textarea[aria-invalid=true]";
      document.querySelector<HTMLElement>(first)?.focus();
      return;
    }
    if (step === 1) return goTo(2);
    const body = interest === "no" ? { interest: false } : {
      interest: true, salary_min: min, salary_max: max, domicile: domicile.trim(), start_date_text: start.trim(),
      availability: slots, wants_hr: wantsHr, note: note.trim() || null,
    };
    setBusy(true);
    try {
      const res = await fetch(`${API}/confirm/${encodeURIComponent(token)}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      if (res.status === 410) return setPhase("gone");
      if (res.status === 409) return setPhase("done");
      if (!res.ok) throw new Error(String(res.status));
      setPhase(interest === "no" ? "withdrawn" : "sent");
    } catch {
      setErrors({ form: "Jawaban belum terkirim. Periksa koneksi Anda lalu tekan Kirim jawaban lagi; isian Anda tetap tersimpan di halaman ini." });
    } finally {
      setBusy(false);
    }
  }

  const where = info && [info.company, info.location].filter(Boolean).join(" · ");
  const pay = info?.salary ? salaryRange(info.salary.min, info.salary.max, { from: "mulai", upTo: "hingga" }) : null;
  const field = (id: keyof Errors, hint?: string) => {
    const by = [hint, errors[id] && `${id}-error`].filter(Boolean).join(" ");
    return { "aria-invalid": errors[id] ? true : undefined, "aria-describedby": by || undefined };
  };
  const err = (id: keyof Errors) => errors[id] && <p id={`${id}-error`} role="alert" className="text-sm text-clay">{errors[id]}</p>;
  const min = parseRupiah(salaryMin);
  const max = parseRupiah(salaryMax);
  const summary: [string, string][] = interest === "yes" ? [
    ["Masih berminat", "Ya"],
    ["Ekspektasi gaji", (max === null ? (min === null ? "" : rupiah(min)) : salaryRange(min, max) ?? "") + " per bulan"],
    ["Domisili", domicile.trim()],
    ["Mulai bekerja", start.trim()],
    ...(wantsHr ? [["Bicara dengan tim HR", "Ya"] as [string, string]] : []),
    ...(note.trim() ? [["Catatan untuk HR", note.trim()] as [string, string]] : []),
  ] : [];

  return (
    <main className="w-full max-w-xl mx-auto px-4 py-6 sm:py-10 flex flex-col gap-4">
      <header className="flex flex-col gap-1">
        <p className="text-sm font-semibold text-teal">{info?.company ? `Rekrutmen ${info.company}` : "Konfirmasi lamaran"}</p>
        <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold tracking-tight break-words">
          {info ? info.job_title : "Konfirmasi lamaran"}
        </h1>
        {where && <p className="muted break-words">{where}</p>}
        {(info?.work_schedule || pay) && (
          <ul className="card p-4 mt-2 flex flex-col gap-2 text-sm">
            {info?.work_schedule && <Fact icon="schedule">Jadwal kerja: {info.work_schedule}</Fact>}
            {pay && <Fact icon="payments"><span className="num">Gaji: {pay} per bulan</span></Fact>}
          </ul>
        )}
      </header>

      {phase === "loading" && <p role="status" className="text-sm muted">Memuat form…</p>}
      {phase === "gone" && <Result icon="link_off" tone="clay" title="Link ini sudah tidak berlaku" body="Pakai link terbaru yang kami kirim lewat email atau WhatsApp." />}
      {phase === "error" && <Result icon="cloud_off" tone="clay" title="Form belum bisa dimuat" body="Periksa koneksi internet Anda, lalu muat ulang halaman ini." />}
      {phase === "done" && <Result icon="task_alt" title="Jawaban sudah diterima" body="Terima kasih. Tim HR sudah meninjau jawaban Anda dan akan menghubungi Anda untuk langkah berikutnya." />}
      {phase === "sent" && <Result icon="task_alt" title="Terima kasih, jawaban Anda sudah kami terima" body="Jawaban Anda diteruskan ke tim HR. Kalau ada yang ingin diubah sebelum HR menghubungi Anda, buka lagi link yang kami kirim." />}
      {phase === "withdrawn" && <Result icon="waving_hand" title="Terima kasih atas kabarnya" body="Lamaran Anda untuk posisi ini kami tutup. Semoga sukses untuk langkah Anda berikutnya." />}

      {phase === "form" && info && (
        <>
          <div className="card p-4 flex flex-col gap-2.5">
            <h2 id="step" tabIndex={-1} className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="chip chip-teal">Langkah {step} dari 2 · {step === 1 ? "Isi jawaban" : "Periksa & kirim"}</span>
              {step === 1 && <span className="muted font-normal">2. Periksa & kirim</span>}
            </h2>
            <div className="bar" aria-hidden="true"><span style={{ width: step === 1 ? "50%" : "100%" }} /></div>
          </div>

          <form onSubmit={submit} noValidate className="card p-4 sm:p-6 flex flex-col gap-5" aria-labelledby="step">
            {step === 1 ? (
              <>
                <p className="leading-relaxed">
                  Halo{info.first_name ? ` ${info.first_name}` : ""}, untuk melanjutkan proses lamaran Anda, mohon isi beberapa hal di bawah. Sekitar 2 menit.
                </p>
                {info.status === "answered" && (
                  <p className="bg-mark border rule rounded-lg p-3 text-sm flex items-start gap-2"><span className="ms sm mt-0.5" aria-hidden="true">info</span>Anda sudah pernah menjawab. Ubah yang perlu, lalu kirim lagi.</p>
                )}

                <fieldset className="min-w-0 flex flex-col gap-2" aria-describedby={["interest-hint", errors.interest && "interest-error"].filter(Boolean).join(" ")}>
                  <legend className="font-semibold mb-1">Apakah Anda masih berminat dengan posisi ini?</legend>
                  <label className={option}>
                    <input type="radio" name="interest" className="mt-1 size-5 shrink-0 accent-[color:var(--teal)]" checked={interest === "yes"} onChange={() => setInterest("yes")} />
                    <span>Ya, saya masih berminat</span>
                  </label>
                  <label className={option}>
                    <input type="radio" name="interest" className="mt-1 size-5 shrink-0 accent-[color:var(--teal)]" checked={interest === "no"} onChange={() => setInterest("no")} />
                    <span>Tidak, saya mundur dari lamaran ini</span>
                  </label>
                  <p id="interest-hint" className="text-sm muted">Sebelum dikirim, Anda masih bisa memeriksa pilihan ini.</p>
                  {err("interest")}
                </fieldset>

                {interest === "yes" && (
                  <>
                    <fieldset className="min-w-0 flex flex-col gap-3 border-t rule pt-5">
                      <legend className="font-semibold mb-1 float-left w-full">Ekspektasi gaji per bulan (Rp)</legend>
                      <div className="flex flex-col gap-1.5">
                        <label htmlFor="salary_min" className="text-sm!">Paling rendah (Rp)</label>
                        <input id="salary_min" inputMode="numeric" autoComplete="off" className={`${input} num`} placeholder="5.000.000" value={salaryMin} onChange={(e) => setSalaryMin(e.target.value)} {...field("salary", "salary-hint")} />
                      </div>
                      <div className="flex flex-col gap-1.5">
                        <label htmlFor="salary_max" className="text-sm!">Paling tinggi (Rp) <span className="muted font-normal">(opsional)</span></label>
                        <input id="salary_max" inputMode="numeric" autoComplete="off" className={`${input} num`} placeholder="5.500.000" value={salaryMax} onChange={(e) => setSalaryMax(e.target.value)} {...field("salary", "salary-hint")} />
                      </div>
                      <p id="salary-hint" className="text-sm muted">Tulis angka lengkap. Kalau satu angka saja, isi kotak pertama.</p>
                      {err("salary")}
                    </fieldset>

                    <div className="flex flex-col gap-1.5">
                      <label htmlFor="domicile" className={label}>Domisili saat ini</label>
                      <input id="domicile" autoComplete="address-level2" maxLength={200} className={input} placeholder="Contoh: Bekasi Timur" value={domicile} onChange={(e) => setDomicile(e.target.value)} {...field("domicile")} />
                      {err("domicile")}
                    </div>

                    <div className="flex flex-col gap-1.5">
                      <label htmlFor="start" className={label}>Kapan bisa mulai bekerja?</label>
                      <input id="start" maxLength={200} className={input} placeholder="Contoh: segera, atau Januari 2027" value={start} onChange={(e) => setStart(e.target.value)} {...field("start")} />
                      {err("start")}
                    </div>

                    {/* No interview time here: it is picked from the slots after HR approves (5 Dec 2026) */}

                    <label className={option}>
                      <input type="checkbox" className="mt-1 size-5 shrink-0 accent-[color:var(--teal)]" checked={wantsHr} onChange={(e) => setWantsHr(e.target.checked)} />
                      <span>Saya ingin bicara langsung dengan tim HR</span>
                    </label>

                    <div className="flex flex-col gap-1.5">
                      <label htmlFor="note" className={label}>Catatan untuk HR <span className="muted font-normal">(opsional)</span></label>
                      <textarea id="note" rows={3} maxLength={1000} className="field leading-relaxed" value={note} onChange={(e) => setNote(e.target.value)} />
                    </div>
                  </>
                )}

                <button type="submit" className="btn btn-primary w-full">
                  <span className="ms" aria-hidden="true">fact_check</span>Lanjut: periksa jawaban
                </button>
              </>
            ) : (
              <>
                {interest === "no" ? (
                  <div className="bg-clay-tint rounded-lg p-4 flex items-start gap-3">
                    <span className="ms text-clay mt-0.5" aria-hidden="true">warning</span>
                    <p className="leading-relaxed">Anda memilih <strong>mundur dari lamaran ini</strong>. Setelah dikirim, lamaran Anda untuk posisi ini kami tutup.</p>
                  </div>
                ) : (
                  <section className="sunk p-4 flex flex-col gap-3" aria-labelledby="summary-title">
                    <h3 id="summary-title" className="font-semibold">Ringkasan jawaban Anda</h3>
                    <dl className="flex flex-col gap-2">
                      {summary.map(([k, v]) => (
                        <div key={k} className="flex flex-col">
                          <dt className="text-sm muted">{k}</dt>
                          <dd className="break-words whitespace-pre-line">{v}</dd>
                        </div>
                      ))}
                    </dl>
                  </section>
                )}

                {errors.form && <p role="alert" className="text-sm text-clay">{errors.form}</p>}
                <div className="flex flex-col-reverse sm:flex-row gap-3">
                  <button type="button" className="btn btn-ghost sm:flex-1" onClick={() => goTo(1)} disabled={busy}>
                    <span className="ms" aria-hidden="true">edit</span>Ubah jawaban
                  </button>
                  <button type="submit" className={`btn sm:flex-1 ${interest === "no" ? "btn-clay" : "btn-primary"}`} disabled={busy}>
                    <span className="ms" aria-hidden="true">send</span>{busy ? "Mengirim…" : "Kirim jawaban"}
                  </button>
                </div>
              </>
            )}
            <p className="text-sm muted">Jawaban Anda hanya dibaca tim HR. Keputusan tetap di tangan HR, bukan sistem otomatis.</p>
          </form>
        </>
      )}
    </main>
  );
}
