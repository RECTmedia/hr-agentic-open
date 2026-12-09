"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

// HR's fallback when Cal.com can't be checked. The same step as a real booking, so Bahan wawancara follows.
export function MarkBookedDialog({ applicationId, name }: { applicationId: string; name: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [when, setWhen] = useState("");
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function onOpenChange(next: boolean) {
    if (busy) return;
    setOpen(next);
    setError(null);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!when) return setError("Isi tanggal dan jam wawancara.");
    const link = url.trim();
    if (link && !link.startsWith("https://")) return setError("Masukkan link meeting lengkap yang diawali https, atau kosongkan.");
    setBusy(true);
    setError(null);
    try {
      // datetime-local has no zone: the interview time is entered in WIB, like every time in the app
      await api(`/applications/${applicationId}/mark-booked`, {
        method: "POST",
        body: JSON.stringify({ start_at: `${when}:00+07:00`, meeting_url: link || null }),
      });
      router.refresh();
      setBusy(false);
      onOpenChange(false);
    } catch (err) {
      setError(apiMessage(err));
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger render={<button type="button" className="btn btn-text neutral" />}>
        <span className="ms sm" aria-hidden="true">edit_calendar</span>Isi jadwal manual<span className="sr-only"> untuk {name}</span>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="text-lg font-bold">Isi jadwal manual</DialogTitle>
          <DialogDescription>
            Pakai ini kalau {name} sudah sepakat jadwal tetapi jadwalnya tidak terbaca dari Cal.com. Setelah disimpan, status jadi Terjadwal dan Bahan wawancara disiapkan.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`booked-at-${applicationId}`}>Tanggal dan jam (WIB)</label>
            <input id={`booked-at-${applicationId}`} type="datetime-local" className="field num" value={when}
              onChange={(e) => setWhen(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`booked-url-${applicationId}`}>Link meeting (boleh kosong)</label>
            <input id={`booked-url-${applicationId}`} type="url" inputMode="url" autoComplete="off" className="field" value={url}
              onChange={(e) => setUrl(e.target.value)} />
          </div>
          {error && <p role="alert" className="text-sm text-clay">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onOpenChange(false)}>Batal</button>
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Menyimpan…" : "Simpan jadwal"}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
