"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";

type Action = "shortlist" | "reject" | "rescreen";

type Props = { applicationId: string; shortlisted: boolean; canShortlist: boolean; canRetry: boolean };

export function DecisionButtons({ applicationId, shortlisted, canShortlist, canRetry }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Shortlist and reject stay disabled on success: the refresh changes the stage and this component disappears.
  // A retry ends back in review, so it re-enables.
  async function act(action: Action) {
    if (busy) return;
    setBusy(action);
    setError(null);
    try {
      await api(`/applications/${applicationId}/actions`, { method: "POST", body: JSON.stringify({ action }) });
      router.refresh();
      if (action === "rescreen") setBusy(null);
    } catch (e) {
      setError(apiMessage(e));
      setBusy(null);
    }
  }

  return (
    <div className="flex flex-col gap-1.5 items-start md:items-end md:ml-auto">
      <div className="flex flex-wrap items-center gap-2">
        {!shortlisted && (
          <button type="button" className="btn btn-primary min-h-11 px-5 text-base" disabled={busy !== null || !canShortlist} onClick={() => act("shortlist")}>
            <span className="ms" aria-hidden="true">send</span>{busy === "shortlist" ? "Mengirim…" : "Kirim form konfirmasi"}
          </button>
        )}
        <button type="button" className="btn btn-clay min-h-11 px-5 text-base" disabled={busy !== null} onClick={() => act("reject")}>
          <span className="ms" aria-hidden="true">close</span>{busy === "reject" ? "Menolak…" : "Tolak"}
        </button>
        {canRetry && (
          <button type="button" className="btn btn-ghost" disabled={busy !== null} onClick={() => act("rescreen")}>
            <span className="ms" aria-hidden="true">refresh</span>{busy === "rescreen" ? "Menilai ulang…" : "Nilai ulang CV"}
          </button>
        )}
      </div>
      {!shortlisted && !canShortlist && <p className="text-xs muted">Tambah email atau nomor WA dulu.</p>}
      {error && <p role="alert" className="text-sm text-clay">{error}</p>}
    </div>
  );
}
