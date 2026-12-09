"use client";

import { useEffect, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { Help } from "@/components/help";
import { StatusChip, useReport, type OnStatus, type Status } from "./status";

type View = { name: string; effective_name: string; logo: string | null };
const MAX = 300 * 1024;

// The company name and logo candidates see on /karir; the name also signs emails and WhatsApp messages.
export function CompanyForm({ onStatus }: { onStatus: OnStatus }) {
  const [view, setView] = useState<View | null>(null);
  const [name, setName] = useState("");
  const [logo, setLogo] = useState<string | null>(null); // a newly picked file, as a data URL
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    api<View>("/settings/company").then((v) => { setView(v); setName(v.name); }, (e) => setNote({ tone: "error", text: apiMessage(e) }));
  }, []);

  function pick(file: File | undefined) {
    setNote(null);
    if (!file) return;
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) return setNote({ tone: "error", text: "Logo harus PNG, JPG, atau WebP." });
    if (file.size > MAX) return setNote({ tone: "error", text: "Logo terlalu besar. Maksimal 300 KB." });
    const reader = new FileReader();
    reader.onload = () => setLogo(String(reader.result));
    reader.readAsDataURL(file);
  }

  async function save(clearLogo = false) {
    setBusy(true);
    setNote(null);
    try {
      const v = await api<View>("/settings/company", {
        method: "PUT",
        body: JSON.stringify({ name, logo: clearLogo ? null : logo, clear_logo: clearLogo }),
      });
      setView(v);
      setLogo(null);
      setNote({ tone: "ok", text: clearLogo ? "Logo dihapus." : "Tersimpan. Tampil di halaman lowongan." });
    } catch (e) {
      setNote({ tone: "error", text: apiMessage(e) });
    }
    setBusy(false);
  }

  const shown = logo ?? view?.logo ?? null;
  const status: Status = view ? (view.effective_name ? { tone: "ok", text: "Siap" } : { tone: "warn", text: "Nama belum diisi" })
    : note?.tone === "error" ? { tone: "warn", text: "Gagal dimuat" } : null;
  useReport(onStatus, status);
  return (
    <section aria-labelledby="company" className="card p-4 sm:p-6 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="company" className="text-lg font-semibold">Perusahaan</h2>
        <StatusChip status={status} />
      </div>
      <p className="text-sm muted leading-relaxed">
        Nama dan logo ini tampil di halaman lowongan (/karir). Nama juga dipakai di email dan WhatsApp ke kandidat.
      </p>
      {view && (
        <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); save(); }}>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="company-name">Nama perusahaan</label>
            <input id="company-name" className="field" maxLength={80} value={name} onChange={(e) => setName(e.target.value)}
              placeholder={view.effective_name || "PT Contoh Sejahtera"} />
            {!name.trim() && view.effective_name && <p className="text-xs muted">Kosong: memakai &ldquo;{view.effective_name}&rdquo; dari konfigurasi server.</p>}
          </div>
          <div className="flex flex-col gap-1.5">
            <span className="flex items-center gap-1.5">
              <span id="company-logo-label" className="text-[13px] font-semibold">Logo<span className="sr-only"> (PNG, JPG, atau WebP, maksimal 300 KB)</span></span>
              <Help text="PNG, JPG, atau WebP, maksimal 300 KB." />
            </span>
            <div className="flex flex-wrap items-center gap-3">
              <span className="sunk border rule w-16 h-16 grid place-items-center overflow-hidden shrink-0">
                {/* eslint-disable-next-line @next/next/no-img-element -- a small logo from the API or a data URL: next/image can't optimise either */}
                {shown ? <img src={shown} alt={`Logo ${name || view.effective_name}`} className="max-w-full max-h-full object-contain p-1" />
                  : <span className="ms muted" aria-hidden="true">image</span>}
              </span>
              {/* The native picker's own text is in the browser's language; this label is the visible button. */}
              <input id="company-logo" type="file" accept="image/png,image/jpeg,image/webp" className="sr-only peer"
                aria-labelledby="company-logo-label company-logo-button" onChange={(e) => pick(e.target.files?.[0])} />
              <label htmlFor="company-logo" className="btn btn-ghost peer-focus:outline peer-focus:outline-2 peer-focus:outline-[color:var(--teal)]">
                <span className="ms" aria-hidden="true">upload</span>
                <span id="company-logo-button">{logo ? "Logo baru dipilih" : view.logo ? "Ganti logo" : "Pilih logo"}</span>
              </label>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 border-t rule pt-4">
            <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Menyimpan…" : "Simpan"}</button>
            {view.logo && !logo && <button type="button" className="btn btn-clay" disabled={busy} onClick={() => save(true)}>Hapus logo</button>}
          </div>
        </form>
      )}
      {note && <p role={note.tone === "error" ? "alert" : "status"} className={`text-sm ${note.tone === "error" ? "text-clay" : "text-teal"}`}>{note.text}</p>}
    </section>
  );
}
