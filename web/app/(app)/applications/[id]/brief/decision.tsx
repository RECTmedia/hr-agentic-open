"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { DEMO_STOP_AT_INTERVIEW } from "@/lib/demo";

type Action = "offer" | "reject" | "rebrief";

function useAct(applicationId: string) {
  const router = useRouter();
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function act(action: Action) {
    if (busy) return;
    setBusy(action);
    setError(null);
    try {
      await api(`/applications/${applicationId}/actions`, { method: "POST", body: JSON.stringify({ action }) });
      router.refresh();
      // An offer or reject ends on a new stage chip (this component unmounts); a rebrief returns to the same page.
      if (action === "rebrief") setBusy(null);
    } catch (e) {
      setError(apiMessage(e));
      setBusy(null);
    }
  }
  return { busy, error, act };
}

export function DecisionButtons({ applicationId, name }: { applicationId: string; name: string }) {
  const { busy, error, act } = useAct(applicationId);
  const [open, setOpen] = useState(false);
  return (
    <>
      {!DEMO_STOP_AT_INTERVIEW && (
        // Only the stage changes; nothing is sent to the candidate, so the dialog says so before HR commits.
        <Dialog open={open} onOpenChange={(next) => busy === null && setOpen(next)}>
          <DialogTrigger render={<button type="button" className="btn btn-primary w-full" disabled={busy !== null} aria-describedby="offer-hint" />}>
            <span className="ms" aria-hidden="true">check_circle</span>Tandai untuk penawaran
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle className="text-lg font-bold">Tandai {name} untuk penawaran?</DialogTitle>
              <DialogDescription>Tahap kandidat berubah menjadi “Penawaran”. Tidak ada pesan yang dikirim ke kandidat.</DialogDescription>
            </DialogHeader>
            {error && <p role="alert" className="text-sm text-clay">{error}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" className="btn btn-ghost" disabled={busy !== null} onClick={() => setOpen(false)}>Batal</button>
              <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => act("offer")}>
                {busy === "offer" ? "Menandai…" : "Tandai untuk penawaran"}
              </button>
            </div>
          </DialogContent>
        </Dialog>
      )}
      {!DEMO_STOP_AT_INTERVIEW && <p id="offer-hint" className="text-xs muted">Tahap berubah ke Penawaran. Tidak ada pesan ke kandidat.</p>}
      {!DEMO_STOP_AT_INTERVIEW && <hr className="border-t rule" />}
      <button type="button" className="btn btn-clay w-full" disabled={busy !== null} onClick={() => act("reject")} aria-describedby="reject-hint">
        <span className="ms" aria-hidden="true">cancel</span>{busy === "reject" ? "Menolak…" : "Tolak"}
      </button>
      <p id="reject-hint" className="text-xs muted">Dipindah ke Kabar penolakan. Belum ada pesan terkirim.</p>
      {error && !open && <p role="alert" className="text-sm text-clay">{error}</p>}
    </>
  );
}

export function RebriefButton({ applicationId }: { applicationId: string }) {
  const { busy, error, act } = useAct(applicationId);
  return (
    <div className="flex flex-col gap-1.5 items-start">
      <button type="button" className="btn btn-ghost" disabled={busy !== null} onClick={() => act("rebrief")}>
        <span className="ms" aria-hidden="true">refresh</span>{busy ? "Membuat ulang…" : "Buat ulang bahan wawancara"}
      </button>
      {error && <p role="alert" className="text-sm text-clay">{error}</p>}
    </div>
  );
}
