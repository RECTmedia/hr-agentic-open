"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";

type Result = { accepted: { application_id: string; filename: string }[]; rejected: { filename: string; reason: string }[] };

export function UploadZone({ jobId, title, empty }: { jobId: string; title: string; empty: boolean }) {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);

  async function upload(files: FileList | File[]) {
    if (busy || files.length === 0) return;
    const body = new FormData();
    for (const f of files) body.append("files", f);
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api<Result>(`/jobs/${jobId}/cvs`, { method: "POST", body }));
      router.refresh();
    } catch (e) {
      setError(apiMessage(e));
    }
    setBusy(false);
    if (input.current) input.current.value = "";
  }

  const preventDefault = (e: React.DragEvent) => e.preventDefault();
  const fileInput = (
    <input
      ref={input}
      id="cv-drop"
      type="file"
      accept=".pdf,image/*"
      multiple
      className="sr-only"
      disabled={busy}
      onChange={(e) => upload(e.target.files ?? [])}
    />
  );
  const drop = (e: React.DragEvent) => {
    e.preventDefault();
    upload(e.dataTransfer.files);
  };

  const messages = (
    <>
      <div aria-live="polite">
        {busy && <p className="text-sm muted">Mengunggah… biarkan halaman ini tetap terbuka.</p>}
        {result && result.accepted.length > 0 && (
          <p className="text-sm">
            {result.accepted.length} CV ditambahkan. Penilaian sudah dimulai.
          </p>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-clay">{error}</p>}
      {result && result.rejected.length > 0 && (
        <div role="alert" className="rounded-md px-3 py-2 text-sm bg-clay-tint">
          <p className="font-semibold text-clay">
            {result.rejected.length} file tidak ditambahkan
          </p>
          <ul className="mt-1 flex flex-col gap-0.5">
            {result.rejected.map((r, i) => (
              <li key={i} className="break-words">{r.filename}: {r.reason}</li>
            ))}
          </ul>
        </div>
      )}
    </>
  );

  // A board with CVs: a header button (it still takes a drop); the messages take their own row under the header buttons.
  if (!empty) {
    return (
      <>
        <label
          htmlFor="cv-drop"
          onDragOver={preventDefault}
          onDrop={drop}
          className="btn btn-primary cursor-pointer has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2"
          style={{ outlineColor: "var(--teal)" }}
          aria-disabled={busy}
        >
          <span className="ms" aria-hidden="true">upload_file</span>{busy ? "Mengunggah…" : "Unggah CV"}
          {fileInput}
        </label>
        <div className="basis-full order-last flex flex-col gap-2 text-left">{messages}</div>
      </>
    );
  }

  return (
    <div className="mt-5 flex flex-col gap-2">
      <label
        htmlFor="cv-drop"
        onDragOver={preventDefault}
        onDrop={drop}
        className="card flex flex-col items-center gap-3 px-6 py-12 text-center border-dashed has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2"
        style={{ borderWidth: 2, outlineColor: "var(--teal)" }}
      >
        <span className="ms text-teal" style={{ fontSize: 40 }} aria-hidden="true">cloud_upload</span>
        <span className="text-lg font-bold">Unggah CV (PDF/gambar) atau tarik ke sini</span>
        <span className="text-sm muted max-w-md">Setiap CV dinilai terhadap checklist {title}, biasanya kurang dari semenit.</span>
        <span className="btn btn-primary mt-2" aria-disabled={busy}>
          <span className="ms" aria-hidden="true">upload</span>{busy ? "Mengunggah…" : "Pilih file"}
        </span>
        {fileInput}
      </label>
      {messages}
    </div>
  );
}
