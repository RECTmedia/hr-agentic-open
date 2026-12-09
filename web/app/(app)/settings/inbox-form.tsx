"use client";

import { useEffect, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { StatusChip, useReport, type OnStatus, type Status } from "./status";

// Whether the agent talks with people with no application waiting (open jobs, CVs, applying), or stays silent.
export function InboxForm({ onStatus }: { onStatus: OnStatus }) {
  const [reply, setReply] = useState<boolean | null>(null);
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    api<{ reply: boolean }>("/settings/inbox").then((r) => setReply(r.reply), (e) => setNote({ tone: "error", text: apiMessage(e) }));
  }, []);

  async function save(next: boolean) {
    setReply(next);
    setNote(null);
    try {
      await api("/settings/inbox", { method: "PUT", body: JSON.stringify({ reply: next }) });
      setNote({ tone: "ok", text: "Tersimpan." });
    } catch (e) {
      setReply(!next);
      setNote({ tone: "error", text: apiMessage(e) });
    }
  }

  const status: Status = reply === null ? (note?.tone === "error" ? { tone: "warn", text: "Gagal dimuat" } : null)
    : reply ? { tone: "ok", text: "Balas otomatis aktif" } : { tone: "none", text: "Balas otomatis mati" };
  useReport(onStatus, status);

  return (
    <section aria-labelledby="inbox" className="card p-4 sm:p-6 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="inbox" className="text-lg font-semibold">Pesan belum dikenali</h2>
        <StatusChip status={status} />
      </div>
      <p className="text-sm muted leading-relaxed">
        Pesan WhatsApp atau email dari bukan kandidat tampil di Beranda dan dihapus otomatis setelah 30 hari.
      </p>
      {reply !== null && (
        <label className="flex items-start gap-2 cursor-pointer min-h-11 sm:min-h-0">
          <input type="checkbox" role="switch" className="mt-1" checked={reply} onChange={(e) => save(e.target.checked)} />
          <span className="text-sm font-normal">
            <span className="font-semibold">Balas otomatis</span>
            <span className="muted">: agent membalas orang yang belum punya lamaran, menjelaskan lowongan yang dibuka, dan menerima CV lewat WhatsApp atau email. CV disimpan untuk lowongan berikutnya hanya bila pengirimnya membalas SIMPAN (atau YA saat melamar); yang lain dihapus dalam 7 hari, dan pengirim bisa membalas HAPUS kapan saja. Matikan agar agent tidak membalas sama sekali dan CV yang dikirim tidak disimpan. Kandidat yang sedang ditanya konfirmasi atau memilih jadwal tetap dibalas. Perubahan langsung tersimpan.</span>
          </span>
        </label>
      )}
      {note && <p role={note.tone === "error" ? "alert" : "status"} className={`text-sm ${note.tone === "error" ? "text-clay" : "text-teal"}`}>{note.text}</p>}
    </section>
  );
}
