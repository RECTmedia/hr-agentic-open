"use client";

import { useRealtime } from "@/lib/realtime";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Help } from "@/components/help";

type Slot = { id: string; start_at: string; end_at: string; application_id: string | null; candidate: string | null };

const when = (iso: string) =>
  new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Jakarta", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
    .format(new Date(iso)).replace(":", ".");

const HOW = "Undangan wawancara berisi slot kosong ini; kandidat memilih dengan membalas WhatsApp atau email. Tanpa slot kosong, undangan menunggu.";

// Decision 5 Dec 2026: HR enters the interview slots here; the invite lists the free ones and candidates pick one by
// WhatsApp or email. No free slot: invites wait, and adding one sends them.
export function SlotsPanel({ jobId, canAct, waiting }: { jobId: string; canAct: boolean; waiting: number }) {
  const router = useRouter();
  const [slots, setSlots] = useState<Slot[] | null>(null);
  const [date, setDate] = useState("");
  const [time, setTime] = useState("10:00");
  const [minutes, setMinutes] = useState(30);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const fetchSlots = useCallback(() => api<{ slots: Slot[] }>(`/jobs/${jobId}/slots`).then(
    (r) => setSlots(r.slots), (e) => setNote({ tone: "error", text: apiMessage(e) })), [jobId]);
  useEffect(() => { fetchSlots(); }, [fetchSlots]);
  useRealtime([{ table: "interview_slots", filter: `job_id=eq.${jobId}` }], fetchSlots); // a candidate books one by chat

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!date || !time) return setNote({ tone: "error", text: "Isi tanggal dan jam." });
    setBusy(true);
    setNote(null);
    try {
      const r = await api<{ invites_sent: number }>(`/jobs/${jobId}/slots`, {
        method: "POST", body: JSON.stringify({ start_at: `${date}T${time}:00+07:00`, minutes }),
      });
      setNote({ tone: "ok", text: r.invites_sent ? `Slot ditambahkan. ${r.invites_sent} undangan yang tertunda sedang dikirim.` : "Slot ditambahkan." });
      await fetchSlots();
      router.refresh();
    } catch (err) {
      setNote({ tone: "error", text: (err as { status?: number }).status === 422 ? "Pilih tanggal dan jam yang belum lewat." : apiMessage(err) });
    }
    setBusy(false);
  }

  async function remove(id: string) {
    setNote(null);
    try {
      await api(`/jobs/${jobId}/slots/${id}`, { method: "DELETE" });
      await fetchSlots();
    } catch (err) {
      setNote({ tone: "error", text: apiMessage(err) });
    }
  }

  const free = slots?.filter((s) => !s.application_id).length ?? 0;
  return (
    <details className="mt-3 card px-4 py-3" open={waiting > 0 || free === 0}>
      <summary className="cursor-pointer rounded font-semibold flex flex-wrap items-center gap-2 min-h-11 sm:min-h-0 focus-visible:outline-2 focus-visible:outline-offset-2">
        <span className="ms sm text-teal" aria-hidden="true">event_available</span>
        Slot wawancara
        <Help text={HOW} />
        <span className={`chip num ${free > 0 ? "chip-teal" : ""}`}>{free} kosong</span>
        {waiting > 0 && <span className="chip chip-clay num">{waiting} undangan menunggu slot</span>}
      </summary>
      {slots === null ? (
        <p role="status" className="mt-2 text-sm muted">Memuat slot…</p>
      ) : slots.length === 0 ? (
        <p className="mt-2 text-sm">Belum ada slot. Tambahkan minimal satu supaya undangan bisa terkirim.</p>
      ) : (
        <ul className="mt-2 flex flex-col gap-1 text-sm">
          {slots.map((s) => (
            <li key={s.id} className="sunk rounded-md px-2.5 py-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="num">{when(s.start_at)} WIB</span>
              {s.application_id ? (
                <Link href={`/applications/${s.application_id}`} className="chip chip-teal hover:underline">Dipilih: {s.candidate ?? "kandidat"}</Link>
              ) : (
                <span className="muted">Kosong</span>
              )}
              {canAct && !s.application_id && (
                <button type="button" className="btn btn-text clay ml-auto" onClick={() => remove(s.id)}>
                  Hapus<span className="sr-only"> slot {when(s.start_at)}</span>
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canAct && (
        <form onSubmit={add} className="mt-3 flex flex-wrap items-end gap-2">
          <div className="flex flex-col gap-1">
            <label htmlFor={`slot-date-${jobId}`} className="text-sm">Tanggal</label>
            <input id={`slot-date-${jobId}`} type="date" className="field num" value={date} onChange={(e) => setDate(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={`slot-time-${jobId}`} className="text-sm">Jam (WIB)</label>
            <input id={`slot-time-${jobId}`} type="time" className="field num" value={time} onChange={(e) => setTime(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor={`slot-len-${jobId}`} className="text-sm">Durasi</label>
            <select id={`slot-len-${jobId}`} className="field" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
              {[30, 45, 60].map((m) => <option key={m} value={m}>{m} menit</option>)}
            </select>
          </div>
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Menyimpan…" : "Tambah slot"}</button>
        </form>
      )}
      {note && <p role={note.tone === "error" ? "alert" : "status"} className={`mt-2 text-sm ${note.tone === "error" ? "text-clay" : "text-teal"}`}>{note.text}</p>}
    </details>
  );
}
