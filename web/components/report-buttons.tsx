"use client";

import { useState } from "react";
import { apiMessage } from "@/lib/api";
import { downloadReport, type ReportFormat, type ReportKind } from "@/lib/reports";

// PDF first and primary: the one most HR open in a meeting; Excel is for further sorting.
const FORMATS: { format: ReportFormat; label: string; icon: string; cls: string }[] = [
  { format: "pdf", label: "PDF", icon: "download", cls: "btn-primary" },
  { format: "xlsx", label: "Excel", icon: "table_view", cls: "btn-ghost" },
];

// The download state both report UIs share. Buttons use aria-disabled={busy !== null}, not disabled, so keyboard
// focus stays on the pressed one; run() ignores presses while a download runs.
export function useReportDownload(kind: ReportKind, jobId?: string) {
  const [busy, setBusy] = useState<ReportFormat | null>(null);
  const [error, setError] = useState("");

  async function run(format: ReportFormat) {
    if (busy) return;
    setBusy(format);
    setError("");
    try {
      await downloadReport(kind, format, jobId);
    } catch (e) {
      setError(apiMessage(e));
    } finally {
      setBusy(null);
    }
  }

  return { busy, error, run };
}

// Always mounted, so a screen reader hears "Preparing…" when it appears.
export const PreparingStatus = ({ busy }: { busy: boolean }) => (
  <span role="status" aria-live="polite" className="sr-only">{busy ? "Menyiapkan…" : ""}</span>
);

// name: what the report is called for screen readers, e.g. "Finalist comparison for Finance Manager".
export function ReportButtons({ kind, jobId, name }: { kind: ReportKind; jobId?: string; name: string }) {
  const { busy, error, run } = useReportDownload(kind, jobId);

  return (
    <div className="flex flex-col items-end gap-2">
      <div className="flex flex-wrap justify-end gap-2">
        {FORMATS.map((f) => (
          <button key={f.format} type="button" onClick={() => run(f.format)} aria-disabled={busy !== null} className={`btn ${f.cls}`}>
            <span className="ms" aria-hidden="true">{f.icon}</span>
            {busy === f.format ? "Menyiapkan…" : `Unduh ${f.label}`}
            <span className="sr-only">: {name}</span>
          </button>
        ))}
      </div>
      <PreparingStatus busy={busy !== null} />
      {error && <p role="alert" className="text-sm text-clay text-right">{error}</p>}
    </div>
  );
}
