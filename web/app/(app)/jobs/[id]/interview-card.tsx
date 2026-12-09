"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { WorkTrail } from "@/components/work-trail";
import { MarkBookedDialog } from "./mark-booked-dialog";

// Cards for everything after the shortlist click. Strings are formatted on the server (WIB, relative to its clock).
export type InterviewCardData = {
  id: string;
  kind: "shortlisted" | "invited" | "booked" | "cancelled" | "decision" | "offer";
  readyAgo?: string | null; // shortlisted: when HR approved Siap wawancara
  name: string;
  email: string | null;
  sentAgo: string | null; // invited: when the link went out
  reminderOn: string | null; // invited: when the automatic reminder went out
  startLabel: string | null; // booked: "Sat 5 Dec, 14:30"
  meetingUrl: string | null;
  doneAgo: string | null; // decision: how long since the interview
  briefFailed: boolean;
  yesAgo: string | null; // offer: when HR chose to make an offer
  startDate?: string | null; // the candidate's answer to "kapan bisa mulai bekerja"
};

type Action = "invite" | "resend" | "reject" | "check";
// Status chip + word per card kind (labels as in lib/stages).
const STATUS: Record<InterviewCardData["kind"], { label: string; cls: string }> = {
  shortlisted: { label: "Siap wawancara", cls: "chip-teal" },
  invited: { label: "Undangan dikirim", cls: "" },
  booked: { label: "Wawancara terjadwal", cls: "chip-teal" },
  cancelled: { label: "Jadwal dibatalkan", cls: "chip-clay" },
  decision: { label: "Wawancara selesai", cls: "" },
  offer: { label: "Penawaran", cls: "chip-teal" },
};
const strip = "flex items-start gap-1.5 rounded-md px-2 py-1.5 text-sm";

export function InterviewCard({ card, canAct }: { card: InterviewCardData; canAct: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [resent, setResent] = useState(false);
  const [checked, setChecked] = useState<string | null>(null);

  // Run the same Cal.com check as the 2-minute poller immediately. A found booking moves the card on refresh.
  async function check() {
    if (busy) return;
    setBusy("check");
    setError(null);
    setChecked(null);
    try {
      const r = await api<{ booked: boolean }>(`/applications/${card.id}/check-booking`, { method: "POST" });
      router.refresh();
      setChecked(r.booked ? "Jadwal ditemukan. Bahan wawancara sedang disiapkan." : "Kandidat ini belum pilih jadwal.");
    } catch (e) {
      setError(apiMessage(e));
    }
    setBusy(null);
  }

  // Invite and reject stay disabled on success: the refresh moves the card. A resend keeps it in place.
  async function act(action: Action) {
    if (busy) return;
    setBusy(action);
    setError(null);
    setResent(false);
    try {
      await api(`/applications/${card.id}/actions`, { method: "POST", body: JSON.stringify({ action }) });
      router.refresh();
      if (action === "resend") {
        setResent(true);
        setBusy(null);
      }
    } catch (e) {
      setError(apiMessage(e));
      setBusy(null);
    }
  }

  const brief = `/applications/${card.id}/brief`;
  const sr = <span className="sr-only"> untuk {card.name}</span>;
  const send = (action: "invite" | "resend", idle: string) => (
    <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => act(action)}>
      <span className="ms sm" aria-hidden="true">send</span>{busy === action ? "Mengirim…" : idle}{sr}
    </button>
  );
  const rejectNote = `reject-note-${card.id}`;
  const reject = (
    <>
      <button type="button" className="btn btn-text clay ml-auto" disabled={busy !== null} aria-describedby={rejectNote} onClick={() => act("reject")}>
        {busy === "reject" ? "Menolak…" : "Tolak"}{sr}
      </button>
      <p id={rejectNote} className="basis-full text-right text-xs muted">Masuk ke Kabar penolakan, belum dikirim</p>
    </>
  );
  const briefLink = (label: string, cls = "btn btn-text") => (
    <Link href={brief} className={cls}><span className="ms sm" aria-hidden="true">description</span>{label}{sr}</Link>
  );

  let body: React.ReactNode;
  let actions: React.ReactNode = null;
  if (card.kind === "shortlisted") {
    body = card.readyAgo && (
      <p className="flex items-center gap-1.5 text-sm muted num">
        <span className="ms sm text-teal" aria-hidden="true">verified</span>Disetujui {card.readyAgo}
      </p>
    );
    actions = canAct && <>{send("invite", "Kirim undangan wawancara")}{reject}</>;
  } else if (card.kind === "invited") {
    body = (
      <>
        <p className={`${strip} bg-[color:var(--sunk)]`}>
          <span className="ms sm" aria-hidden="true">schedule</span>
          <span>Undangan terkirim, belum pilih jadwal{card.sentAgo && <span className="num"> · {card.sentAgo}</span>}</span>
        </p>
        {card.reminderOn && (
          <span className="chip self-start" title={`Pengingat dikirim otomatis ${card.reminderOn}`}>
            Pengingat<span className="ms sm" aria-hidden="true">check</span><span className="sr-only"> terkirim {card.reminderOn}</span>
          </span>
        )}
      </>
    );
    // One main action; the rest under "Lainnya" (a native <details>, no menu library).
    actions = canAct && (
      <>
        {send("resend", "Kirim ulang undangan")}
        <details className="relative ml-auto">
          <summary className="btn btn-ghost list-none [&::-webkit-details-marker]:hidden">
            Lainnya{sr}<span className="ms" aria-hidden="true">arrow_drop_down</span>
          </summary>
          <div className="absolute right-0 z-10 mt-1 card p-1 shadow-lg flex flex-col items-stretch min-w-52 [&>*]:justify-start">
            <button type="button" className="btn btn-text" disabled={busy !== null} onClick={check} title="Jadwal dari Cal.com juga dicek otomatis tiap 2 menit.">
              <span className="ms sm" aria-hidden="true">sync</span>{busy === "check" ? "Mengecek…" : "Cek jadwal di Cal.com"}{sr}
            </button>
            <MarkBookedDialog applicationId={card.id} name={card.name} />
            <button type="button" className="btn btn-text clay" disabled={busy !== null} title="Masuk ke Kabar penolakan, belum dikirim" onClick={() => act("reject")}>
              <span className="ms sm" aria-hidden="true">close</span>{busy === "reject" ? "Menolak…" : "Tolak"}{sr}
            </button>
          </div>
        </details>
      </>
    );
  } else if (card.kind === "booked") {
    body = (
      <p className="flex items-center gap-1.5 text-[15px] num">
        <span className="ms muted" aria-hidden="true">calendar_today</span>Terjadwal: <strong>{card.startLabel}</strong>
      </p>
    );
    actions = <>{meeting(card.meetingUrl, card.name)}{briefLink("Bahan wawancara", "btn btn-ghost flex-1")}</>;
  } else if (card.kind === "cancelled") {
    body = <p className={`${strip} bg-clay-tint`}><span className="ms sm text-clay" aria-hidden="true">event_busy</span>Kandidat membatalkan wawancara.</p>;
    actions = canAct && send("resend", "Kirim ulang undangan");
  } else if (card.kind === "decision") {
    body = (
      <>
        <p className="text-sm muted">Wawancara selesai {card.doneAgo}</p>
        {card.briefFailed
          ? <p className="flex items-start gap-1.5 text-sm text-clay font-medium"><span className="ms sm" aria-hidden="true">warning</span>Bahan wawancara dari AI gagal dibuat</p>
          : <p className="flex items-start gap-1.5 text-sm text-teal font-medium"><span className="ms sm" aria-hidden="true">assignment_turned_in</span>Bahan dan catatan siap</p>}
      </>
    );
    actions = briefLink(canAct ? "Buka & putuskan" : "Buka bahan wawancara");
  } else {
    body = <p className="text-sm font-medium">Ditandai untuk penawaran{card.yesAgo && ` ${card.yesAgo}`}</p>;
    actions = canAct && reject;
  }

  return (
    <article className="card p-4 flex flex-col gap-2.5">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="min-w-0 flex-1">
          <h3 className="text-lg font-medium break-words max-w-full"><Link href={`/applications/${card.id}`} className="inline-flex items-center min-h-6 hover:underline">{card.name}</Link></h3>
          {card.kind === "shortlisted" && card.email && <p className="text-xs muted break-words">{card.email}</p>}
          {card.startDate && <p className="text-xs muted break-words">Bisa mulai: {card.startDate}</p>}
        </div>
        <span className={`chip shrink-0 ${STATUS[card.kind].cls}`}>{STATUS[card.kind].label}</span>
      </div>
      {body}
      <WorkTrail applicationId={card.id} compact refreshKey={JSON.stringify(card)} />
      {actions && <div className="flex flex-wrap items-center gap-x-2 gap-y-2 pt-1">{actions}</div>}
      {resent && <p role="status" className="text-xs muted">Undangan dikirim ulang.</p>}
      {checked && <p role="status" className="text-xs muted">{checked}</p>}
      {error && <p role="alert" className="text-xs text-clay">{error}</p>}
    </article>
  );
}

const meeting = (url: string | null, name: string) =>
  url?.startsWith("https://") && (
    <a href={url} target="_blank" rel="noopener noreferrer" className="btn btn-primary w-full">
      <span className="ms" aria-hidden="true">videocam</span>Buka link meeting<span className="sr-only"> untuk {name} (dibuka di tab baru)</span>
    </a>
  );
