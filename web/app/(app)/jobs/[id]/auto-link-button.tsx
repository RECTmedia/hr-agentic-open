"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";

// Makes this job's booking page in HR's Cal.com (key in Pengaturan) and sets it as the interview link.
export function AutoLinkButton({ jobId, replaces }: { jobId: string; replaces: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function make() {
    if (replaces && !window.confirm("Ganti link jadwal wawancara dengan link baru dari Cal.com?")) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/jobs/${jobId}/interview-link/auto`, { method: "POST" });
      router.refresh();
    } catch (e) {
      setError(apiMessage(e));
    }
    setBusy(false);
  }

  return (
    <>
      <button type="button" className="btn btn-text" disabled={busy} onClick={make}>
        <span className="ms sm" aria-hidden="true">auto_awesome</span>{busy ? "Membuat…" : "Buat link di Cal.com"}
      </button>
      {error && <span role="alert" className="text-clay w-full">{error}</span>}
    </>
  );
}
