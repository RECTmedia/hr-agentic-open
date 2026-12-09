"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { MISSED } from "@/lib/fit";

// A candidate asked to confirm interest, pay, place and start. Strings are formatted on the server.
export type ConfirmCardData = {
  id: string;
  name: string;
  contactState: "sent" | "answered" | "no_response" | "wants_hr" | "unreachable" | null;
  sentAgo: string | null;
  queued: boolean; // the automatic request waits for sending hours (08.00 WIB, confirm_token.next_send_time)
  answeredAgo: string | null; // null: no answer yet (the run waits for the candidate)
  since: string; // ISO time of the answer, or of the request: the board sorts the longest waiting first
  interest: boolean | null;
  salaryMin: number | null;
  salaryMax: number | null;
  domicile: string | null;
  startDate: string | null;
  availability: string[];
  note: string | null;
  conflicts: string[];
  jobSalaryMin: number | null;
  jobSalaryMax: number | null;
  missed: string[]; // Cocok 100% conditions not met (lib/fit.ts); empty: "Setujui & kirim undangan"
  decisionNote: string | null; // why the agent approved by itself, or why it left this to HR (5 Dec 2026)
  lastMessage: { channel: "whatsapp" | "email"; fromCandidate: boolean; text: string; ago: string } | null; // the latest WhatsApp or email, either way
};

type Action = "resend" | "approve" | "approve_invite" | "ask_again" | "reject";
const CONTACT: Record<NonNullable<ConfirmCardData["contactState"]>, string> = {
  sent: "Form konfirmasi terkirim",
  answered: "Sudah menjawab",
  no_response: "Tidak membalas",
  wants_hr: "Minta bicara dengan HR",
  unreachable: "Tidak bisa dihubungi: tidak ada email atau WA",
};
const CONFLICT: Record<string, string> = {
  salary_above_range: "Gaji di atas rentang lowongan",
  domicile_differs: "Domisili berbeda dari lokasi kerja",
};
const strip = "flex items-start gap-1.5 rounded-md px-2 py-1.5 text-sm";
const num = (n: number) => (n / 1_000_000).toLocaleString("id-ID", { maximumFractionDigits: 1 });
// Card format: "Rp5–6 jt"; the full rupiah format is for the header and public pages.
const jt = (min: number, max: number | null) => `Rp${max !== null && max !== min ? `${num(min)}–${num(max)}` : num(min)} jt`;

function salaryLine(c: ConfirmCardData): { asked: string; fit: "in" | "partly" | "above" | null; range: string | null } | null {
  if (c.salaryMin === null) return null;
  const asked = jt(c.salaryMin, c.salaryMax);
  if (c.jobSalaryMax === null) return { asked, fit: null, range: null };
  const range = c.jobSalaryMin !== null ? jt(c.jobSalaryMin, c.jobSalaryMax) : `maks. ${jt(c.jobSalaryMax, null)}`;
  const top = c.salaryMax ?? c.salaryMin;
  return { asked, range, fit: c.salaryMin > c.jobSalaryMax ? "above" : top > c.jobSalaryMax ? "partly" : "in" };
}
const SALARY_FIT = { in: "dalam rentang", partly: "sebagian di atas rentang", above: "di atas rentang" } as const;

export function ConfirmCard({ card, canAct }: { card: ConfirmCardData; canAct: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [resent, setResent] = useState(false);

  async function act(action: Action) {
    if (busy) return;
    setBusy(action);
    setError(null);
    try {
      await api(`/applications/${card.id}/actions`, { method: "POST", body: JSON.stringify({ action }) });
      router.refresh();
      if (action === "resend" || action === "ask_again") setResent(true);
      setBusy(null);
    } catch (e) {
      setError(apiMessage(e));
      setBusy(null);
      if ((e as { status?: number }).status === 502) router.refresh(); // approved, only the invite failed: the card moves
    }
  }

  const sr = <span className="sr-only"> untuk {card.name}</span>;
  const button = (action: Action, icon: string, idle: string, working: string, cls = "btn btn-text") => (
    <button type="button" className={cls} disabled={busy !== null} onClick={() => act(action)}>
      <span className="ms sm" aria-hidden="true">{icon}</span>{busy === action ? working : idle}{sr}
    </button>
  );
  const answered = card.answeredAgo !== null;
  const fit = answered && card.missed.length === 0;
  const check = card.conflicts.length > 0 || card.contactState === "wants_hr";
  const salary = salaryLine(card);
  const missed = card.missed.map((m) => MISSED[m] ?? m);

  return (
    <article className="card p-4 flex flex-col gap-2.5">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="min-w-0 flex-1 flex flex-col items-start gap-1">
          <h3 className="text-lg font-medium break-words max-w-full">
            <Link href={`/applications/${card.id}`} className="inline-flex items-center min-h-6 hover:underline">{card.name}</Link>
          </h3>
          {card.queued ? (
            <span className="chip num"><span className="ms sm" aria-hidden="true">schedule</span>Form konfirmasi dijadwalkan · pukul 08.00</span>
          ) : card.contactState && (
            <span className={`chip whitespace-normal ${card.contactState === "answered" ? "chip-teal" : card.contactState === "sent" ? "" : "chip-clay"}`}>
              {CONTACT[card.contactState]}
              {(answered ? card.answeredAgo : card.sentAgo) && <span className="num font-normal"> · {answered ? card.answeredAgo : card.sentAgo}</span>}
            </span>
          )}
        </div>
      </div>

      {answered && card.interest && (
        <dl className="sunk border rule p-3 text-sm flex flex-col gap-1">
          {salary && (
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <dt className="inline muted">Gaji</dt>
              <dd className="inline num break-words">{salary.asked}</dd>
              {salary.fit && (
                <dd className={`chip ${salary.fit === "in" ? "chip-teal" : "chip-clay"}`} title={`Rentang lowongan ${salary.range}`}>
                  <span className="ms sm" aria-hidden="true">{salary.fit === "in" ? "check" : "warning"}</span>
                  {SALARY_FIT[salary.fit]}<span className="sr-only"> (rentang lowongan {salary.range})</span>
                </dd>
              )}
            </div>
          )}
          <div><dt className="inline muted">Domisili: </dt><dd className="inline break-words">{card.domicile ?? "Belum dikonfirmasi"}</dd></div>
          <div><dt className="inline muted">Bisa mulai: </dt><dd className="inline break-words">{card.startDate ?? "Belum dikonfirmasi"}</dd></div>
          {card.availability.length > 0 && (
            <div><dt className="inline muted">Waktu wawancara: </dt><dd className="inline break-words">{card.availability.join(", ")}</dd></div>
          )}
          {card.note && <div><dt className="inline muted">Catatan: </dt><dd className="inline break-words">{card.note}</dd></div>}
        </dl>
      )}
      {card.lastMessage && (
        <div className="sunk rounded-md px-2 py-1.5 text-sm flex flex-col gap-0.5">
          <p className="text-xs muted flex items-center gap-1">
            <span className="ms sm" role="img" aria-label={card.lastMessage.channel === "email" ? "Email" : "WhatsApp"}>{card.lastMessage.channel === "email" ? "mail" : "chat"}</span>
            <span className="num">{card.lastMessage.fromCandidate ? "Kandidat" : "Agent Kandidat"} · {card.lastMessage.ago}</span>
            <Link href={`/applications/${card.id}/percakapan`} className="btn btn-text ml-auto">
              Lihat percakapan<span className="sr-only"> dengan {card.name}</span>
            </Link>
          </p>
          <p className="break-words line-clamp-1">{card.lastMessage.text}</p>
        </div>
      )}
      {fit && (
        <p className={`${strip} bg-teal-tint font-semibold text-teal`}>
          <span className="ms sm fill mt-0.5" aria-hidden="true">verified</span>
          <span>Cocok 100%</span>
        </p>
      )}
      {answered && !fit && card.interest && (
        <p className="text-sm muted break-words" title={missed.length > 1 ? missed.join(", ") : undefined}>
          Belum cocok 100%: {missed[0]}
          {missed.length > 1 && <> <span className="chip">+{missed.length - 1}</span><span className="sr-only">: {missed.slice(1).join(", ")}</span></>}
        </p>
      )}
      {check && (
        <p className={`${strip} bg-clay-tint`}>
          <span className="ms sm text-clay mt-0.5" aria-hidden="true">flag</span>
          <span><strong>Perlu dicek:</strong> {[...card.conflicts.map((c) => CONFLICT[c] ?? c), ...(card.contactState === "wants_hr" ? ["Kandidat minta bicara dengan HR"] : [])].join(" · ")}</span>
        </p>
      )}

      {card.decisionNote && (
        <p className="text-sm flex items-start gap-1.5">
          <span className="ms sm text-teal mt-0.5" aria-hidden="true">smart_toy</span>
          <span><span className="font-semibold">Agent HR:</span> {card.decisionNote}</span>
        </p>
      )}

      {canAct && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 pt-1">
          {fit ? (
            <>
              {button("approve_invite", "event_available", "Setujui & kirim undangan", "Mengirim…", "btn btn-primary w-full")}
              <Link href={`/applications/${card.id}`} className="btn btn-text">
                Lihat detail{sr}
              </Link>
            </>
          ) : answered ? (
            <>
              {button("approve_invite", "event_available", "Setujui & kirim undangan", "Mengirim…", "btn btn-primary w-full")}
              {/* ask_again and resend both open a fresh form; after an answer, that drops the old answers (graph.request_confirmation) */}
              {button("ask_again", "refresh", "Kirim ulang form (jawaban lama dihapus)", "Mengirim…")}
            </>
          ) : (
            button("resend", "send", "Kirim ulang form", "Mengirim…")
          )}
          <button type="button" className="btn btn-text clay ml-auto" disabled={busy !== null} aria-describedby={`reject-note-${card.id}`} onClick={() => act("reject")}>
            {busy === "reject" ? "Menolak…" : "Tolak"}{sr}
          </button>
          <p id={`reject-note-${card.id}`} className="basis-full text-right text-xs muted">Masuk ke Kabar penolakan, belum dikirim</p>
        </div>
      )}
      {resent && <p role="status" className="text-xs muted">Form dikirim ulang. Link lama tidak berlaku.</p>}
      {error && <p role="alert" className="text-xs text-clay">{error}</p>}
    </article>
  );
}
