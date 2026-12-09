"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { JobDetailsFields, detailsError, readJobDetails, type JobDetails } from "@/components/job-details-fields";

export function JobDetailsDialog({ jobId, current }: { jobId: string; current: JobDetails }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<JobDetails | null>(null); // until the refresh brings the new values
  const shown = saved ?? current;
  const empty = shown.salary_min === null && shown.salary_max === null && !shown.location && !shown.work_schedule;

  function onOpenChange(next: boolean) {
    if (busy) return;
    setOpen(next);
    setError(null);
  }

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const details = readJobDetails(new FormData(e.currentTarget));
    const problem = detailsError(details);
    if (problem) return setError(problem);
    setBusy(true);
    setError(null);
    try {
      await api(`/jobs/${jobId}/details`, { method: "PUT", body: JSON.stringify(details) });
      setSaved(details);
      router.refresh();
      setBusy(false);
      onOpenChange(false);
    } catch (err) {
      setError((err as { status?: number }).status === 422 ? "Periksa kolom gaji, lokasi, dan jadwal kerja." : apiMessage(err));
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger render={<button type="button" className="btn btn-ghost" />}>
        <span className="ms sm" aria-hidden="true">{empty ? "add" : "edit"}</span>
        {empty ? "Tambah gaji, lokasi & jadwal kerja" : "Ubah"}
        {!empty && <span className="sr-only"> gaji, lokasi, dan jadwal kerja</span>}
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="text-lg font-bold">Gaji, lokasi, dan jadwal kerja</DialogTitle>
          <DialogDescription>Kandidat mengonfirmasinya di form konfirmasi. Tidak dipakai untuk menilai CV.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <JobDetailsFields value={shown} />
          {error && <p role="alert" className="text-sm text-clay">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onOpenChange(false)}>Batal</button>
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Menyimpan…" : "Simpan"}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
