"use client";

import { useEffect, useState, type FormEvent } from "react";
import { api, apiMessage } from "@/lib/api";
import { StatusChip, useReport, type OnStatus, type Status } from "./status";

type Field = {
  name: string;
  label: string;
  type?: "password" | "email" | "url";
  placeholder?: string;
  hint?: string;
  requiredForStatus?: boolean;
};

const INTEGRATIONS = {
  resend: {
    title: "Email (Resend)",
    fields: [
      { name: "resend_api_key", label: "Kunci akses Resend", type: "password", placeholder: "re_…", requiredForStatus: true },
      { name: "email_from", label: "Alamat pengirim", placeholder: "Rekrutmen <hr@perusahaan.com>", requiredForStatus: true,
        hint: "Untuk mengirim ke kandidat, gunakan alamat dari domain yang terverifikasi di Resend." },
      { name: "email_redirect_to", label: "Alamat tujuan uji coba", type: "email",
        hint: "Alihkan email rekrutmen ke alamat ini untuk uji coba. Kosongkan untuk memakai alamat penerima asli." },
      { name: "resend_webhook_secret", label: "Secret webhook Resend", type: "password", placeholder: "whsec_…",
        hint: "Salin signing secret dari detail webhook di dashboard Resend untuk memverifikasi balasan email." },
    ],
  },
  openwa: {
    title: "WhatsApp (OpenWA)",
    fields: [
      { name: "openwa_url", label: "URL API OpenWA", type: "url", placeholder: "https://wa.perusahaan.com/api",
        hint: "Jika mengganti server, isi juga kunci akses untuk server yang baru.", requiredForStatus: true },
      { name: "openwa_api_key", label: "Kunci akses OpenWA", type: "password", requiredForStatus: true },
      { name: "openwa_session", label: "ID sesi OpenWA", hint: "Salin UUID sesi dari OpenWA.", requiredForStatus: true },
      { name: "whatsapp_webhook_secret", label: "Secret webhook WhatsApp", type: "password",
        hint: "Gunakan secret yang sama di pengaturan webhook OpenWA.", requiredForStatus: true },
      { name: "whatsapp_allowed_numbers", label: "Nomor WhatsApp yang diizinkan", placeholder: "0812-3456-7890, +6285711112222",
        hint: "Pisahkan dengan koma. Kosong berarti tidak ada pesan masuk yang diproses, kecuali WHATSAPP_ALLOW_ALL_NUMBERS aktif di server." },
    ],
  },
} satisfies Record<string, { title: string; fields: Field[] }>;

type Provider = keyof typeof INTEGRATIONS;
type View = {
  values: Record<string, string>;
  sources: Record<string, "pengaturan" | "env" | null>;
};
type Note = { tone: "ok" | "error"; text: string } | null;

export function IntegrationForm({ provider, onStatus }: { provider: Provider; onStatus: OnStatus }) {
  const { title, fields }: { title: string; fields: Field[] } = INTEGRATIONS[provider];
  const path = `/settings/integrations/${provider}`;
  const [current, setCurrent] = useState<View | null>(null);
  const [draft, setDraft] = useState<Record<string, string | null>>({});
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<Note>(null);

  useEffect(() => {
    api<View>(path).then(setCurrent, (e) => setNote({ tone: "error", text: apiMessage(e) }));
  }, [path]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!current || saving || Object.keys(draft).length === 0) return;
    setSaving(true);
    setNote(null);
    try {
      setCurrent(await api<View>(path, { method: "PUT", body: JSON.stringify(draft) }));
      setDraft({});
      setNote({ tone: "ok", text: "Tersimpan." });
    } catch (e) {
      setNote({ tone: "error", text: apiMessage(e) });
    } finally {
      setSaving(false);
    }
  }

  const filled = current && fields.filter((field) => field.requiredForStatus)
    .every(({ name, type }) => type === "password" ? current.sources[name] : current.values[name]);
  const status: Status = current ? (filled ? { tone: "ok", text: "Terisi" } : { tone: "none", text: "Belum lengkap" })
    : note?.tone === "error" ? { tone: "warn", text: "Gagal dimuat" } : null;
  useReport(onStatus, status);

  return (
    <form aria-labelledby={`${provider}-heading`} className="card p-4 sm:p-6 flex flex-col gap-4" onSubmit={save}>
      <div className="flex flex-wrap items-center gap-2">
        <h2 id={`${provider}-heading`} className="text-lg font-semibold">{title}</h2>
        <StatusChip status={status} />
      </div>
      {!current && !note && <p role="status" className="text-sm muted">Memuat pengaturan…</p>}
      {current && (
        <fieldset className="min-w-0 flex flex-col gap-4" disabled={saving} aria-label={title}>
          {fields.map(({ name, label, type = "text", placeholder, hint }) => {
            const value = draft[name];
            const source = current.sources[name];
            const restoring = value === null;
            const isSecret = type === "password";
            return (
              <div key={name} className="flex flex-col gap-1.5">
                <label htmlFor={name}>{label}</label>
                <input id={name} type={type} autoComplete={isSecret ? "new-password" : "off"} spellCheck={false}
                  maxLength={2048} className="field" aria-describedby={`${name}-hint`}
                  value={value === undefined ? current.values[name] ?? "" : value ?? ""}
                  placeholder={isSecret && source && !restoring ? "Terisi. Isi hanya untuk mengganti." : placeholder}
                  onChange={(e) => setDraft({ ...draft, [name]: e.target.value })} />
                <p id={`${name}-hint`} className="text-xs muted">
                  {restoring ? "Nilai dari server akan dipakai setelah disimpan."
                    : hint ?? (isSecret ? "Nilai yang tersimpan tidak ditampilkan." : null)}
                </p>
                {source === "pengaturan" && !restoring && (
                  <button type="button" className="btn btn-ghost self-start" aria-label={`Gunakan nilai dari server untuk ${label}`}
                    onClick={() => setDraft({ ...draft, [name]: null })}>Gunakan nilai dari server</button>
                )}
              </div>
            );
          })}
          <div className="flex flex-wrap items-center gap-2 border-t rule pt-4">
            <button type="submit" className="btn btn-primary" disabled={Object.keys(draft).length === 0}>
              {saving ? "Menyimpan…" : "Simpan"}
            </button>
          </div>
        </fieldset>
      )}
      {note && <p role={note.tone === "error" ? "alert" : "status"} className={`text-sm ${note.tone === "error" ? "text-clay" : "text-teal"}`}>{note.text}</p>}
    </form>
  );
}
