"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

// Closing is for good (no reopening), so it waits until no candidate is still in progress; the API checks it too.
export function CloseJobButton({ jobId, title, inProgress }: { jobId: string; title: string; inProgress: number }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const blocked = inProgress > 0;

  async function close() {
    setBusy(true);
    setError(null);
    try {
      await api(`/jobs/${jobId}/close`, { method: "POST" });
      router.push("/jobs");
    } catch (e) {
      setError(apiMessage(e));
      setBusy(false);
    }
  }

  // The reason first, then the button. Blocked: a really disabled button, no dialog.
  return (
    <div className="mt-1 flex flex-col items-start gap-2 text-sm">
      {blocked ? (
        <>
          <span id="close-job-why" className="num">Masih ada {inProgress} kandidat yang sedang diproses.</span>
          <button type="button" className="btn btn-clay" disabled aria-describedby="close-job-why"><span className="ms" aria-hidden="true">lock</span>Tutup lowongan</button>
        </>
      ) : (
        <Dialog open={open} onOpenChange={(next) => !busy && setOpen(next)}>
          <span className="muted">Lowongan tidak bisa dibuka lagi.</span>
          <DialogTrigger render={<button type="button" className="btn btn-clay" />}><span className="ms" aria-hidden="true">lock</span>Tutup lowongan</DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle className="text-lg font-bold">Tutup lowongan {title}?</DialogTitle>
              <DialogDescription>
                Lowongan tidak bisa dibuka lagi, lamaran baru tidak diterima, dan lowongan hilang dari daftar Lowongan.
              </DialogDescription>
            </DialogHeader>
            {error && <p role="alert" className="text-sm text-clay">{error}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setOpen(false)}>Batal</button>
              <button type="button" className="btn btn-clay" disabled={busy} onClick={close}>{busy ? "Menutup…" : "Tutup lowongan"}</button>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
