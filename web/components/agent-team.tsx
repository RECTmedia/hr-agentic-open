"use client";

import Link from "next/link";
import { OPEN_AGENT_HR } from "@/components/assistant/chat-panel";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { Help } from "@/components/help";

// The two built-in agents, what they do now, what waits, and their limits. Numbers come from the database.
type Run = { status: "running" | "done" | "failed"; started_at: string; finished_at: string | null } | null;
type Status = {
  date: string;
  rerun: boolean;
  hr: { run: Run; cards_today: number; waiting: number; scheduled: boolean };
  kandidat: { active: number; contacted: number; answered: number; to_hr: number; not_replied: number; queued: number; next_reminder: string | null; whatsapp_on: boolean };
  tools: { penilai: string; penjadwal: string[] };
  workshop: Practice | null; // populated when practice mode (WORKSHOP_W9_ENABLED) is active
};
type WorkerState = { task: string; status: "menunggu" | "bekerja" | "menunggu_booking" | "selesai" | "gagal"; fallback: "berhasil" | "gagal" | null; candidate: string | null; at: string };
type Practice = {
  workers: Partial<Record<"penilai_cv" | "penjadwal", WorkerState>>;
  events: { at: string; actor: "manager" | "worker" | "app"; kind: string; summary: string | null; worker: string; candidate: string | null; application_id: string }[];
};
type Step = { at: string; text: string; candidate: string | null; job: string | null; application_id?: string };
type Who = "hr" | "kandidat";

const jam = (iso: string) => new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Jakarta", hour: "2-digit", minute: "2-digit" }).format(new Date(iso)).replace(":", ".");
const hari = (iso: string) => new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Jakarta", weekday: "long", day: "numeric", month: "long" }).format(new Date(iso));

const TOOLS_HELP = "Alat bekerja otomatis untuk kedua agent, bukan agent sendiri. Angkanya hitungan hari ini.";

const LIMITS: Record<Who, { boleh: string[]; tidak: string[] }> = {
  hr: {
    boleh: ["Membaca kondisi lowongan", "Menyiapkan kartu keputusan dan ringkasan pagi", "Menjawab pertanyaan HR"],
    tidak: ["Setujui", "Kirim undangan", "Tolak"],
  },
  kandidat: {
    boleh: ["Menghubungi kandidat", "Mencatat jawaban lamaran yang sedang dibahas", "Meneruskan pertanyaan ke HR"],
    tidak: ["Melihat data kandidat lain", "Mengubah status seleksi", "Menawar gaji", "Menyebut rentang gaji perusahaan"],
  },
};

function runText(run: Run): { text: string; tone: "" | "chip-teal" | "chip-clay"; icon: string } {
  if (!run) return { text: "Cek pagi: belum jalan", tone: "", icon: "schedule" };
  if (run.status === "running") return { text: "Cek pagi: sedang berjalan", tone: "chip-teal", icon: "autorenew" };
  if (run.status === "failed") return { text: "Cek pagi: gagal", tone: "chip-clay", icon: "error" };
  return { text: `Cek pagi: selesai ${jam(run.finished_at ?? run.started_at)}`, tone: "chip-teal", icon: "check_circle" };
}

export function AgentTeam({ compact = false, isHr }: { compact?: boolean; isHr: boolean }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState(false);
  const fetchStatus = useCallback(() => api<Status>("/agents/status").then((s) => { setStatus(s); setError(false); }, () => setError(true)), []);
  const load = useCallback(() => { setError(false); fetchStatus(); }, [fetchStatus]);
  useEffect(() => { fetchStatus(); }, [fetchStatus]);
  // while the morning run works, look again every few seconds so the card shows when it finishes
  useEffect(() => {
    if (status?.hr.run?.status !== "running") return;
    const t = setInterval(fetchStatus, 5000);
    return () => clearInterval(t);
  }, [status?.hr.run?.status, fetchStatus]);

  if (error) return (
    <p role="alert" className="card p-4 text-sm text-clay flex flex-wrap items-center gap-2">
      Status agent belum bisa dimuat.<button type="button" className="btn btn-text" onClick={load}>Coba lagi</button>
    </p>
  );
  if (!status) return <p role="status" className="card p-4 text-sm muted">Memuat status agent…</p>;

  const k = status.kandidat;
  const cards = [
    <AgentCard key="hr" who="hr" icon="assignment_ind" compact={compact} name="Agent HR" role="Menyiapkan keputusan untuk HR" status={status} isHr={isHr} reload={load}
      now={runText(status.hr.run)}
      stats={[{ n: status.hr.cards_today, label: "Kartu disiapkan hari ini" }, { n: status.hr.waiting, label: "Menunggu keputusan Anda" }]}
      waiting={status.hr.waiting ? `${status.hr.waiting} keputusan menunggu Anda` : "Tidak ada keputusan yang menunggu Anda"}
      next={status.hr.scheduled ? "Cek pagi besok 06.30" : "Cek pagi belum dijadwalkan"} />,
    <AgentCard key="kandidat" who="kandidat" icon="forum" compact={compact} name="Agent Kandidat" role="Menghubungi kandidat" status={status} isHr={isHr} reload={load}
      now={{ text: k.active ? `${k.active} percakapan aktif` : "Tidak ada percakapan aktif", tone: k.active ? "chip-teal" : "", icon: "chat" }}
      stats={[
        { n: k.contacted, label: "Dihubungi hari ini" }, { n: k.answered, label: "Jawaban masuk" }, { n: k.to_hr, label: "Diteruskan ke HR" },
        { n: k.not_replied, label: "Belum membalas" }, { n: k.queued, label: "Pesan menunggu jam kirim" },
      ]}
      waiting={k.not_replied || k.queued ? `${k.not_replied} kandidat belum membalas, ${k.queued} pesan menunggu jam kirim` : "Tidak ada kandidat atau pesan yang menunggu"}
      next={k.next_reminder ? `Pengingat ${hari(k.next_reminder)} ${jam(k.next_reminder)}` : "Belum ada pengingat terjadwal"} />,
  ];

  return (
    <div className="flex flex-col gap-3">
      <ul className={`grid grid-cols-1 sm:grid-cols-2 ${compact ? "gap-3" : "gap-4"}`}>{cards}</ul>
      {!compact && status.workshop && <WorkshopPractice practice={status.workshop} />}
      {!compact && (
        <section aria-labelledby="tools" className="card p-4 flex flex-col gap-3">
          <h2 id="tools" className="flex items-center gap-2 font-semibold">
            Alat<Help text={TOOLS_HELP} />
          </h2>
          <ul className="flex flex-wrap gap-2">
            {[
              ["Penilai CV", status.tools.penilai],
              ["Penjadwal", status.tools.penjadwal.join(", ")],
              ["Laporan", "dibuat saat diminta"],
            ].map(([name, text]) => (
              <li key={name} className="chip border rule px-3! py-2! text-sm! gap-2! max-w-full whitespace-normal!">
                <span className="w-2 h-2 rounded-full shrink-0 bg-[color:var(--teal)]" aria-hidden="true" />
                <span><strong>{name}</strong>: <span className="num">{text}</span></span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function AgentCard(p: {
  who: Who; icon: string; compact: boolean; name: string; role: string; status: Status; isHr: boolean; reload: () => void;
  now: { text: string; tone: string; icon: string }; stats: { n: number; label: string }[]; waiting: string; next: string;
}) {
  // Beranda's "Lihat aktivitas" lands on /agents#hr or #kandidat with that panel open (cards only render client-side)
  const [open, setOpen] = useState(() => !p.compact && typeof window !== "undefined" && window.location.hash === `#${p.who}`);
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (open) heading.current?.focus(); }, [open]);
  const close = () => { setOpen(false); opener.current?.focus(); };

  return (
    <li id={p.compact ? undefined : p.who} className={`card flex flex-col min-w-0 scroll-mt-20 ${p.compact ? "p-4 gap-2" : "p-4 sm:p-6 gap-4"}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-start gap-3 min-w-0">
          {!p.compact && <span className="icon-tile" aria-hidden="true"><span className="ms">{p.icon}</span></span>}
          <div className="min-w-0">
            <h3 className={`font-bold break-words ${p.compact ? "" : "text-lg"}`}>{p.name}</h3>
            <p className="text-sm muted">{p.role}</p>
          </div>
        </div>
        <span className={`chip chip-lg ${p.now.tone} max-w-full whitespace-normal`}><span className="ms" aria-hidden="true">{p.now.icon}</span>{p.now.text}</span>
      </div>
      {!p.compact && (
        <>
          <ul className="grid grid-cols-2 gap-3">
            {p.stats.map((x) => (
              <li key={x.label} className="sunk border rule p-4 flex flex-col gap-1">
                <span className="text-2xl font-bold num">{x.n}</span>
                <span className="text-sm muted">{x.label}</span>
              </li>
            ))}
          </ul>
          <p className="card px-3 py-2 text-sm flex items-center gap-2" style={{ background: "var(--paper)" }}>
            <span className="ms sm text-teal" aria-hidden="true">schedule</span>
            <span><span className="muted">Berikutnya: </span><strong className="num">{p.next}</strong></span>
          </p>
        </>
      )}
      {p.compact && <p className="text-sm"><span className="font-semibold">Menunggu: </span><span className="num">{p.waiting}</span></p>}
      {p.who === "kandidat" && !p.status.kandidat.whatsapp_on && !p.compact && (
        <p className="text-xs muted">WhatsApp tidak aktif di sesi ini. Jawaban lewat form email tetap dihitung.</p>
      )}
      <div className={`flex flex-col sm:flex-row sm:flex-wrap gap-2 ${p.compact ? "border-t rule pt-2" : ""}`}>
        {p.compact ? (
          <Link href={`/agents#${p.who}`} className="btn btn-text self-start">Lihat aktivitas<span className="sr-only"> {p.name}</span></Link>
        ) : (
          <>
            {p.who === "hr" && p.isHr && <RunNow status={p.status} reload={p.reload} />}
            {p.who === "hr" && (
              <button type="button" className="btn btn-ghost" onClick={() => window.dispatchEvent(new Event(OPEN_AGENT_HR))}>
                <span className="ms sm" aria-hidden="true">forum</span>Chat
              </button>
            )}
            <button ref={opener} type="button" className="btn btn-ghost" aria-expanded={open} onClick={() => (open ? close() : setOpen(true))}>
              <span className="ms sm" aria-hidden="true">history</span>Lihat aktivitas<span className="sr-only"> {p.name}</span>
            </button>
          </>
        )}
      </div>
      {open && <Activity who={p.who} name={p.name} heading={heading} close={close} />}
      {!p.compact && (
        <details className="group text-sm border-t rule pt-3 mt-auto">
          <summary className="cursor-pointer list-none [&::-webkit-details-marker]:hidden rounded min-h-11 flex items-center justify-between gap-2 text-base font-semibold focus-visible:outline-2">
            Batasan agent<span className="ms muted transition-transform group-open:rotate-180" aria-hidden="true">expand_more</span>
          </summary>
          <dl className="flex flex-col gap-1 pt-1">
            <div><dt className="inline font-semibold text-teal">Bisa: </dt><dd className="inline">{LIMITS[p.who].boleh.join(" · ")}</dd></div>
            <div><dt className="inline font-semibold text-clay">Tanpa HR, tidak bisa: </dt><dd className="inline">{LIMITS[p.who].tidak.join(" · ")}</dd></div>
          </dl>
        </details>
      )}
    </li>
  );
}

function RunNow({ status, reload }: { status: Status; reload: () => void }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const run = status.hr.run;
  const done = run?.status === "done" && !status.rerun;
  const disabled = busy || run?.status === "running" || done;

  async function start() {
    setBusy(true);
    setNote(null);
    try {
      await api("/agent/run-now", { method: "POST" });
      setNote({ tone: "ok", text: "Cek pagi dimulai. Hasilnya muncul di Beranda." });
      reload();
    } catch (e) {
      setNote({ tone: "error", text: apiMessage(e) });
    }
    setBusy(false);
  }

  return (
    // contents: the notes drop below the whole button row (order-last + basis-full), not under this button only.
    <div className="contents">
      <button type="button" className="btn btn-primary" disabled={disabled} onClick={start}
        title={done ? "Cek pagi sudah jalan hari ini" : undefined}>
        <span className="ms sm" aria-hidden="true">play_arrow</span>
        {busy ? "Menjalankan…" : "Jalankan cek pagi"}
      </button>
      {done && !note && <p className="basis-full order-last text-sm muted">Cek pagi sudah berjalan hari ini. Hasilnya muncul di Beranda.</p>}
      {run?.status === "failed" && <p className="basis-full order-last text-sm text-clay">Cek pagi gagal. Anda bisa menjalankannya lagi.</p>}
      {note && <p role={note.tone === "error" ? "alert" : "status"} className={`basis-full order-last text-sm ${note.tone === "error" ? "text-clay" : "muted"}`}>{note.text}</p>}
    </div>
  );
}

function Activity({ who, name, heading, close }: { who: Who; name: string; heading: React.RefObject<HTMLHeadingElement | null>; close: () => void }) {
  const [steps, setSteps] = useState<Step[] | null>(null);
  const [error, setError] = useState(false);
  const fetchSteps = useCallback(() => api<{ steps: Step[] }>(`/agents/${who}/activity`).then((r) => { setSteps(r.steps); setError(false); }, () => setError(true)), [who]);
  const load = () => { setError(false); fetchSteps(); };
  useEffect(() => { fetchSteps(); }, [fetchSteps]);

  return (
    <section className="sunk rounded-md p-3 flex flex-col gap-2" aria-labelledby={`act-${who}`}>
      <div className="flex items-center justify-between gap-2">
        <h4 id={`act-${who}`} ref={heading} tabIndex={-1} className="font-semibold text-sm focus-visible:outline-2">Aktivitas {name}</h4>
        <button type="button" className="btn btn-text text-sm" onClick={close}>Tutup aktivitas</button>
      </div>
      {error && <p role="alert" className="text-sm text-clay">Aktivitas belum bisa dimuat. <button type="button" className="btn btn-text" onClick={load}>Coba lagi</button></p>}
      {!error && !steps && <p role="status" className="text-sm muted">Memuat aktivitas…</p>}
      {steps?.length === 0 && <p className="text-sm muted">Belum ada aktivitas agent hari ini.</p>}
      {who === "kandidat" && !!steps?.length && <p className="text-xs muted">Klik nama kandidat untuk membuka percakapannya.</p>}
      {!!steps?.length && (
        <ol className="flex flex-col gap-1.5 text-sm">
          {steps.map((s, i) => (
            <li key={i} className="break-words">
              <span className="num muted">{jam(s.at)}</span> · {s.text}{s.candidate && <> · {s.application_id
                ? <Link href={`/applications/${s.application_id}/percakapan`} className="underline underline-offset-2">{s.candidate}<span className="sr-only">, lihat percakapan</span></Link>
                : s.candidate}</>}{s.job && <span className="muted"> ({s.job})</span>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

const WORKER_STATUS: Record<WorkerState["status"], { text: string; tone: string }> = {
  menunggu: { text: "Menunggu tugas", tone: "" },
  bekerja: { text: "Sedang bekerja", tone: "chip-teal" },
  menunggu_booking: { text: "Menunggu jadwal dipilih", tone: "" },
  selesai: { text: "Selesai", tone: "chip-teal" },
  gagal: { text: "Gagal", tone: "chip-clay" },
};
const WORKERS = [
  { key: "penilai_cv" as const, name: "Worker · Penilai CV", job: "Merangkum hasil penilaian CV yang sudah tersimpan." },
  { key: "penjadwal" as const, name: "Worker · Penjadwal & Wawancara", job: "Membuat link setelah HR klik “Kirim undangan wawancara”, menunggu jadwal dipilih, lalu menyiapkan pertanyaan wawancara." },
];

// Practice mode: Manager + 2 workers (workshop-ai/), separate from the app's 2 built-in agents.
function WorkshopPractice({ practice }: { practice: Practice }) {
  const delegated = practice.events.filter((e) => e.actor === "manager");
  return (
    <section aria-labelledby="practice" className="sunk rounded-lg p-3 sm:p-4 flex flex-col gap-3">
      <div>
        <h2 id="practice" className="font-bold">Latihan workshop (bukan bagian produk)</h2>
        <p className="text-sm muted">Manager membagi tugas ke dua worker. HR tetap menyetujui keputusan rekrutmen.</p>
      </div>
      <div className="card p-3 flex flex-col gap-1.5">
        <h3 className="font-semibold">Manager</h3>
        {delegated.length === 0 ? (
          <p className="text-sm muted">Belum ada tugas yang dijalankan dalam latihan ini.</p>
        ) : (
          <ol className="text-sm flex flex-col gap-1">
            {delegated.slice(0, 5).map((e, i) => (
              <li key={i} className="break-words"><span className="num muted">{jam(e.at)}</span> · {e.summary}{e.candidate && <> · {e.candidate}</>}</li>
            ))}
          </ol>
        )}
      </div>
      <ul className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {WORKERS.map((w) => {
          const s = practice.workers[w.key];
          const st = WORKER_STATUS[s?.status ?? "menunggu"];
          return (
            <li key={w.key} className="card p-3 flex flex-col gap-1.5 min-w-0">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <h3 className="font-semibold break-words">{w.name}</h3>
                <span className={`chip ${st.tone}`}>{st.text}</span>
              </div>
              <p className="text-sm muted">{w.job}</p>
              {s && <p className="text-sm break-words">Terakhir: {s.task}{s.candidate && <> · {s.candidate}</>} <span className="num muted">({jam(s.at)})</span></p>}
              {s?.status === "gagal" && (
                <p className="text-sm">
                  {s.fallback === "berhasil" ? "Cadangan berhasil: alur tetap jalan dengan alat produk." : s.fallback === "gagal" ? "Cadangan gagal." : "Tidak perlu cadangan untuk tugas ini."}
                  {" "}Kalau kode latihan belum selesai, lanjutkan di <code>workshop-ai/agents/manager.py</code>.
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
