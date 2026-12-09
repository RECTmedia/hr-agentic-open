"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";

type State = { url: string } | { error: true } | null; // null while loading
const STALE_MS = 4 * 60 * 1000; // signed links last 5 minutes

export function CvPreview({ applicationId, name, mime }: { applicationId: string; name: string; mime: string }) {
  const [state, setState] = useState<State>(null);
  const [openError, setOpenError] = useState(false);
  const link = useRef<{ url: string; at: number } | null>(null); // newest signed link, for "Open in new tab"

  const fetchUrl = async () => {
    const r = await api<{ url: string }>(`/applications/${applicationId}/cv-url`);
    link.current = { url: r.url, at: Date.now() };
    return r.url;
  };
  const load = () => fetchUrl().then((url) => setState({ url }), () => setState({ error: true }));

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load only depends on applicationId
  }, [applicationId]);

  // The signed link lasts 5 minutes, so retrying always asks for a fresh one.
  const retry = () => {
    setState(null);
    void load();
  };

  // A stale link is replaced before opening. The blank tab is opened first so the click still counts as a user gesture.
  async function openInTab(e: React.MouseEvent) {
    setOpenError(false);
    if (link.current && Date.now() - link.current.at < STALE_MS) return; // plain link navigation
    e.preventDefault();
    const tab = window.open("", "_blank");
    try {
      const url = await fetchUrl();
      if (tab) {
        tab.opener = null;
        tab.location.href = url;
      } else {
        window.open(url, "_blank", "noopener,noreferrer");
      }
    } catch {
      tab?.close();
      setOpenError(true);
    }
  }

  const ok = state && "url" in state ? state : null;

  return (
    <section aria-labelledby="cv" className="card flex flex-col min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-5 py-4 border-b rule">
        <h2 id="cv" className="flex items-center gap-2 text-lg font-semibold"><span className="ms muted" aria-hidden="true">description</span>Dokumen CV</h2>
        {ok && (
          <a href={ok.url} target="_blank" rel="noopener noreferrer" className="btn btn-ghost" onClick={openInTab}>
            <span className="ms" aria-hidden="true">open_in_new</span>Buka di tab baru
          </a>
        )}
      </div>
      <div className="p-5 flex flex-col gap-3">
      {openError && <p role="alert" className="text-sm text-clay">CV tidak bisa dibuka. Coba lagi.</p>}
      {state === null ? (
        <p className="text-sm muted" role="status">Memuat CV…</p>
      ) : !ok ? (
        <div className="flex flex-col items-start gap-2">
          <p role="alert" className="text-sm text-clay">CV tidak bisa dimuat. Link mungkin sudah kedaluwarsa.</p>
          <button type="button" className="btn btn-ghost" onClick={retry}>
            <span className="ms sm" aria-hidden="true">refresh</span>Coba lagi
          </button>
        </div>
      ) : mime === "application/pdf" ? (
        <>
          {/* Phone browsers (Android Chrome) can't show a PDF inside the page, so phones get the open link instead of an empty box. */}
          <div className="flex flex-col items-start gap-3 sm:hidden">
            <p className="text-sm muted">HP ini tidak bisa menampilkan PDF di dalam halaman.</p>
            <a href={ok.url} target="_blank" rel="noopener noreferrer" className="btn btn-primary" onClick={openInTab}>
              <span className="ms sm" aria-hidden="true">open_in_new</span>Buka CV
            </a>
          </div>
          <iframe title={`CV ${name}`} src={ok.url} referrerPolicy="no-referrer" className="card w-full h-[75vh] min-h-[480px] bg-white hidden sm:block" />
        </>
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- short-lived signed URL, no optimisation wanted
        <img src={ok.url} alt={`CV ${name}`} className="card w-full h-auto bg-white" onError={() => setState({ error: true })} />
      )}
      </div>
    </section>
  );
}
