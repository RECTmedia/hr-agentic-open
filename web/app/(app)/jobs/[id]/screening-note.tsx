"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

// Must-haves that few screened CVs meet. SQL pass rates and a fixed sentence, not AI, so no AI mark.
// Nothing shows while loading, on an error, or with no lines (fewer than 20 screened, or every must-have is met often).
export function ScreeningNote({ jobId }: { jobId: string }) {
  const [lines, setLines] = useState<string[]>([]);

  useEffect(() => {
    let current = true;
    api<{ screened: number; lines: string[] }>(`/jobs/${jobId}/pass-rates`).then(
      (r) => {
        if (current) setLines(r.lines);
      },
      () => {},
    );
    return () => {
      current = false;
    };
  }, [jobId]);

  if (lines.length === 0) return null;
  return (
    <section aria-labelledby="screening-note" className="mt-4 sunk p-4 flex flex-col gap-1.5 text-sm">
      <h2 id="screening-note" className="flex items-center gap-2 font-semibold">
        <span className="ms sm text-clay" aria-hidden="true">warning</span>Catatan penilaian
      </h2>
      {lines.map((line, i) => <p key={i} className="num break-words">{line}</p>)}
    </section>
  );
}
