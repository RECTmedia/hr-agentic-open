"use client";

import { PreparingStatus, useReportDownload } from "@/components/report-buttons";
import type { Report } from "@/lib/chat";

// A report the assistant made, as a download card. Both roles can download it.
export function ReportCard({ report }: { report: Report }) {
  const { busy, error, run } = useReportDownload(report.kind, report.job_id ?? undefined);
  const name = report.filename_pdf.replace(/\.pdf$/i, ""); // tells one card's buttons from another's for screen readers

  return (
    <div className="max-w-[90%] card p-4 flex flex-col gap-3">
      <div className="sunk p-3 flex items-center gap-3">
        <span className="ms text-clay" aria-hidden="true">picture_as_pdf</span>
        <p className="flex-1 min-w-0 font-semibold break-words">{report.filename_pdf}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn btn-primary" aria-disabled={busy !== null} onClick={() => run("pdf")}>
          <span className="ms" aria-hidden="true">download</span>
          {busy === "pdf" ? "Menyiapkan…" : "Unduh PDF"}
          <span className="sr-only">: {name}</span>
        </button>
        <button type="button" className="btn btn-ghost" aria-disabled={busy !== null} onClick={() => run("xlsx")}>
          <span className="ms" aria-hidden="true">table_view</span>
          {busy === "xlsx" ? "Menyiapkan…" : "Unduh Excel"}
          <span className="sr-only">: {name}</span>
        </button>
      </div>
      <PreparingStatus busy={busy !== null} />
      {error && <p role="alert" className="text-sm text-clay">{error}</p>}
    </div>
  );
}
