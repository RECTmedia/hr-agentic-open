"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

const INVALID = "Masukkan link lengkap yang diawali https.";

export function InterviewLinkDialog({ jobId, current }: { jobId: string; current: string | null }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function onOpenChange(next: boolean) {
    if (busy) return;
    setOpen(next);
    setError(null);
    if (next) setUrl(current ?? "");
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const value = url.trim();
    if (!value) return setError(INVALID);
    setBusy(true);
    setError(null);
    try {
      await api(`/jobs/${jobId}/interview-link`, { method: "PUT", body: JSON.stringify({ url: value }) });
      router.refresh();
      setBusy(false);
      onOpenChange(false);
    } catch (err) {
      // FastAPI sends a validation-error list as detail for a non-https link.
      setError((err as { status?: number }).status === 422 ? INVALID : apiMessage(err));
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger render={<button type="button" className="btn btn-ghost" />}>
        <span className="ms sm" aria-hidden="true">{current ? "edit" : "add_link"}</span>
        {current ? "Ubah" : "Tambah link jadwal wawancara"}
        {current && <span className="sr-only"> link jadwal wawancara</span>}
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="text-lg font-bold">Link jadwal wawancara</DialogTitle>
          <DialogDescription>
            Tempel link Cal.com untuk wawancara lowongan ini, misalnya cal.com/nama-hr/wawancara. Kandidat menerimanya dengan nama dan email yang sudah terisi.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <label htmlFor="interview-link">Link jadwal wawancara</label>
            <input
              id="interview-link"
              type="url"
              inputMode="url"
              autoComplete="off"
              className="field"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? "interview-link-error" : undefined}
            />
            {error && <p id="interview-link-error" role="alert" className="text-sm text-clay">{error}</p>}
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onOpenChange(false)}>Batal</button>
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Menyimpan…" : "Simpan link"}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
