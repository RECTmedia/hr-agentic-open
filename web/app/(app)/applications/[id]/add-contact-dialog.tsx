"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

const KINDS = {
  email: {
    path: "email", icon: "mail", title: "Tambah email", label: "Alamat email", type: "email", save: "Simpan email",
    valid: (v: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v), invalid: "Masukkan alamat email yang valid.",
    why: (name: string) => `Tambahkan email agar ${name} bisa dikirimi form konfirmasi, undangan, dan kabar.`,
  },
  phone: {
    path: "phone", icon: "call", title: "Tambah nomor WA", label: "Nomor WhatsApp", type: "tel", save: "Simpan nomor",
    valid: (v: string) => v.replace(/\D/g, "").length >= 9, invalid: "Masukkan nomor WhatsApp Indonesia, misalnya 0812 3456 7890.",
    why: (name: string) => `Tambahkan nomor WhatsApp agar ${name} bisa dikirimi form konfirmasi, undangan, dan kabar.`,
  },
} as const;

// HR adds a contact the CV didn't have: an email, or a WhatsApp number (either one makes the candidate reachable).
export function AddContactDialog({ applicationId, name, kind }: { applicationId: string; name: string; kind: keyof typeof KINDS }) {
  const k = KINDS[kind];
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const saved = useRef(false);

  function onOpenChange(next: boolean) {
    if (busy) return;
    if (next) saved.current = false;
    setOpen(next);
    if (!next) {
      setEmail("");
      setError(null);
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const value = email.trim();
    if (!k.valid(value)) return setError(k.invalid);
    setBusy(true);
    setError(null);
    try {
      await api(`/applications/${applicationId}/${k.path}`, { method: "POST", body: JSON.stringify({ [kind]: value }) });
      router.refresh();
      setBusy(false);
      saved.current = true; // the refresh removes this trigger, so focus moves to the page heading instead
      onOpenChange(false);
    } catch (err) {
      // FastAPI sends a validation-error list as detail for a bad address.
      setError((err as { status?: number }).status === 422 ? k.invalid : apiMessage(err));
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger render={<button type="button" className="btn btn-text" />}>
        <span className="ms sm" aria-hidden="true">{k.icon}</span>{k.title}
        <span className="sr-only"> untuk {name}</span>
      </DialogTrigger>
      <DialogContent finalFocus={() => (saved.current ? document.getElementById("candidate-name") : true)}>
        <DialogHeader>
          <DialogTitle className="text-lg font-bold">{k.title}</DialogTitle>
          <DialogDescription>{k.why(name)}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`candidate-${kind}`}>{k.label}</label>
            <input
              id={`candidate-${kind}`}
              type={k.type}
              inputMode={kind === "phone" ? "tel" : "email"}
              autoComplete="off"
              className="field"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? `candidate-${kind}-error` : undefined}
            />
            {error && <p id={`candidate-${kind}-error`} role="alert" className="text-sm text-clay">{error}</p>}
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onOpenChange(false)}>Batal</button>
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Menyimpan…" : k.save}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
