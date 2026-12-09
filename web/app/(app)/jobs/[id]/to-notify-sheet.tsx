"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";

export type Pending = { id: string; name: string; email: string | null; phone: string | null; optedOut: boolean };

// Mirrors notify.reachable on the API: email, else WhatsApp; nobody who sent STOP.
// shortcut: assumes WhatsApp is configured on the server (it is in this deployment); if it is ever off, expose whatsapp.configured() to the web.
const reachable = (i: Pending) => !i.optedOut && Boolean(i.email?.trim() || i.phone);
const contactLine = (i: Pending) =>
  i.optedOut ? "Minta berhenti dihubungi: ditutup tanpa pesan"
  : i.email?.trim() ? i.email
  : i.phone ? `WA ${i.phone}`
  : "Tidak ada email atau WA: ditutup tanpa pesan";
type Sent = { sent: number; unreachable: string[]; failed?: string[] };

export function ToNotifySheet({ jobId, items, canAct }: { jobId: string; items: Pending[]; canAct: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null); // "send" or an application id being undone
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  // A Tolak on any card adds one here: say where it went (React's adjust-state-while-rendering pattern, no effect).
  const [seen, setSeen] = useState(items.length);
  const [moved, setMoved] = useState(false);
  if (items.length !== seen) {
    setSeen(items.length);
    setMoved(items.length > seen);
  }

  const sendable = items.filter(reachable).length;
  const closing = items.length - sendable; // no contact: closed without a message, so the list still empties

  async function run(key: string, request: () => Promise<void>) {
    if (busy) return;
    setBusy(key);
    setError(null);
    setSummary(null);
    try {
      await request();
      router.refresh();
    } catch (e) {
      setError(apiMessage(e));
    }
    setBusy(null);
  }

  const undo = (id: string) =>
    run(id, async () => {
      await api(`/applications/${id}/actions`, { method: "POST", body: JSON.stringify({ action: "undo" }) });
    });

  const send = () =>
    run("send", async () => {
      const r = await api<Sent>(`/jobs/${jobId}/notify-rejections`, { method: "POST" });
      const failed = r.failed?.length ?? 0;
      const parts = [`${r.sent} terkirim`];
      if (r.unreachable.length) parts.push(`${r.unreachable.length} ditutup tanpa pesan (tidak ada kontak)`);
      if (failed) parts.push(`${failed} gagal, Anda bisa mencoba lagi`);
      setSummary(parts.join(". ") + ".");
    });

  // The status region stays mounted so the first rejection is announced too.
  const status = (
    <p role="status" className="basis-full order-last text-sm sm:text-right">
      {moved && "Dipindah ke Kabar penolakan. Belum ada pesan terkirim."}
    </p>
  );
  // Hidden while empty, but kept open after the last send so its summary stays readable.
  if (items.length === 0 && !open) return status;

  return (
    <>
    {status}
    <Sheet open={open} onOpenChange={setOpen}>
      {items.length > 0 && (
        <SheetTrigger render={<button type="button" className="btn btn-clay" />}>
          <span className="ms" aria-hidden="true">mail</span>Kabar penolakan <span className="num">({items.length})</span>
        </SheetTrigger>
      )}
      <SheetContent side="right" className="data-[side=right]:w-full data-[side=right]:sm:max-w-md">
        <SheetHeader>
          <SheetTitle className="text-lg font-bold">Kabar penolakan ({items.length})</SheetTitle>
          <SheetDescription>
            Kandidat yang ditolak menunggu di sini. Belum ada pesan terkirim sampai Anda menekan Kirim. Yang tidak punya email atau WA ditutup tanpa pesan.
          </SheetDescription>
        </SheetHeader>

        <div className="flex-1 overflow-y-auto px-4 flex flex-col gap-2">
          {items.length === 0 && <p className="text-sm muted">Tidak ada yang menunggu kabar penolakan.</p>}
          {items.map((i) => (
            <div key={i.id} className="card p-3 flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <p className="text-sm font-bold break-words">{i.name}</p>
                <p className={`text-xs break-words ${reachable(i) ? "muted" : "text-clay"}`}>{contactLine(i)}</p>
              </div>
              {canAct && (
                <button type="button" className="btn btn-text neutral" disabled={busy !== null} onClick={() => undo(i.id)}>
                  <span className="ms sm" aria-hidden="true">undo</span>{busy === i.id ? "Membatalkan…" : "Batal tolak"}
                  <span className="sr-only"> penolakan {i.name}</span>
                </button>
              )}
            </div>
          ))}
        </div>

        <div className="p-4 flex flex-col gap-2 border-t rule">
          {error && <p role="alert" className="text-sm text-clay">{error}</p>}
          {summary && <p role="status" className="text-sm">{summary}</p>}
          {canAct && (
            <button type="button" className="btn btn-primary" disabled={busy !== null || items.length === 0} onClick={send}>
              <span className="ms" aria-hidden="true">send</span>
              {busy === "send" ? "Mengirim…" : `Kirim ${sendable} kabar penolakan${closing ? `, tutup ${closing} tanpa pesan` : ""}`}
            </button>
          )}
        </div>
      </SheetContent>
    </Sheet>
    </>
  );
}
