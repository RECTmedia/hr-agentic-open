"use client";

import { useEffect, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { StatusChip, useReport, type OnStatus, type Status } from "./status";

type Portal = {
  url: string;
  token_set: boolean;
  source: "pengaturan" | "env" | null;
  dummy_email: string;
  dummy_email_source: "pengaturan" | "env" | null;
};
type Note = { tone: "ok" | "error"; text: string } | null;

// The job portal that serves CVs over MCP; Agent HR pulls applications from it.
export function PortalForm({ onStatus }: { onStatus: OnStatus }) {
  const [current, setCurrent] = useState<Portal | null>(null);
  const [url, setUrl] = useState("");
  const [token, setToken] = useState("");
  const [dummyEmail, setDummyEmail] = useState("");
  const [restoreEmail, setRestoreEmail] = useState(false);
  const [busy, setBusy] = useState<"save" | "test" | "clear" | null>(null);
  const [note, setNote] = useState<Note>(null);
  const [tested, setTested] = useState<boolean | null>(null);

  useEffect(() => {
    api<Portal>("/settings/portal").then((p) => {
      setCurrent(p);
      setUrl(p.url);
      setDummyEmail(p.dummy_email ?? "");
      setRestoreEmail(false);
    }, (e) => setNote({ tone: "error", text: apiMessage(e) }));
  }, []);

  async function save(clearToken = false) {
    setBusy(clearToken ? "clear" : "save");
    setNote(null);
    try {
      const p = await api<Portal>("/settings/portal", {
        method: "PUT",
        body: JSON.stringify({
          url: url.trim(),
          token: token.trim() || null,
          clear_token: clearToken,
          dummy_email: restoreEmail ? null : dummyEmail.trim(),
          clear_dummy_email: restoreEmail,
        }),
      });
      setCurrent(p);
      setDummyEmail(p.dummy_email ?? "");
      setRestoreEmail(false);
      setToken("");
      setTested(null);
      setNote({ tone: "ok", text: clearToken ? "Kunci dihapus." : "Tersimpan." });
    } catch (e) {
      setNote({ tone: "error", text: apiMessage(e) });
    } finally {
      setBusy(null);
    }
  }

  async function test() {
    setBusy("test");
    setNote(null);
    try {
      const r = await api<{ total: number | null; positions: number | null }>("/settings/portal/test", { method: "POST" });
      const what = r.total != null ? `${r.total.toLocaleString("id-ID")} CV` : "katalog";
      setNote({ tone: "ok", text: `Terhubung. Portal punya ${what}${r.positions != null ? ` untuk ${r.positions} posisi` : ""}.` });
      setTested(true);
    } catch (e) {
      setTested(false);
      setNote({ tone: "error", text: apiMessage(e) });
    } finally {
      setBusy(null);
    }
  }

  const status: Status = !current ? (note?.tone === "error" ? { tone: "warn", text: "Gagal dimuat" } : null)
    : tested === true ? { tone: "ok", text: "Terhubung" } : tested === false ? { tone: "warn", text: "Tes gagal" }
    : current.url ? { tone: "ok", text: "Siap" } : { tone: "none", text: "Belum diisi" };
  useReport(onStatus, status);

  return (
    <section aria-labelledby="portal" className="card p-4 sm:p-6 flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="portal" className="text-lg font-semibold">Portal CV</h2>
          <StatusChip status={status} />
        </div>
        <p className="text-sm muted leading-relaxed">
          Portal lowongan tempat Agent HR mengambil CV, misalnya &ldquo;Ambil 20 CV Finance Manager dari portal&rdquo;.
          Jika kosong, Agent HR tidak bisa mengambil CV dari portal.
        </p>
        {current?.source === "env" && <p className="text-sm muted">Saat ini memakai alamat dari server. Isi di sini untuk menggantinya.</p>}
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="portal-url">Alamat portal</label>
        <input id="portal-url" type="url" inputMode="url" autoComplete="off" maxLength={500} className="field"
          placeholder="https://cv-mcp.contoh.com/mcp" value={url} onChange={(e) => setUrl(e.target.value)} />
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="portal-token">Kunci akses portal (token)</label>
        <input id="portal-token" type="password" autoComplete="new-password" maxLength={512} className="field"
          placeholder={current?.token_set ? "Tersimpan. Isi hanya untuk mengganti." : "Token akses dari portal"}
          value={token} onChange={(e) => setToken(e.target.value)} aria-describedby="portal-token-hint" />
        <p id="portal-token-hint" className="text-xs muted">Disimpan di server dan tidak pernah ditampilkan lagi.</p>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="portal-dummy-email">Email dummy CV (MCP)</label>
        <input id="portal-dummy-email" type="email" autoComplete="off" spellCheck={false} maxLength={320} className="field"
          placeholder="nama@gmail.com" value={restoreEmail ? "" : dummyEmail}
          onChange={(e) => { setDummyEmail(e.target.value); setRestoreEmail(false); }}
          aria-describedby="portal-dummy-email-hint" />
        <p id="portal-dummy-email-hint" className="text-xs muted">
          {restoreEmail
            ? "Nilai dari server akan dipakai setelah disimpan."
            : "Opsional. Mengganti email semua CV yang diambil dari portal dengan alias unik (misalnya nama+cv-0001@gmail.com). Kosongkan untuk memakai email bawaan portal."}
        </p>
        {current?.dummy_email_source === "pengaturan" && !restoreEmail && (
          <button type="button" className="btn btn-ghost self-start"
            onClick={() => setRestoreEmail(true)}>Gunakan nilai dari server</button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t rule pt-4">
        <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => save()}>
          {busy === "save" ? "Menyimpan…" : "Simpan"}
        </button>
        <button type="button" className="btn btn-ghost" disabled={busy !== null || !current?.url} onClick={test}>
          <span className="ms sm" aria-hidden="true">network_check</span>{busy === "test" ? "Menguji…" : "Tes koneksi"}
        </button>
        {current?.token_set && current.source === "pengaturan" && (
          <button type="button" className="btn btn-clay" disabled={busy !== null} onClick={() => save(true)}>
            {busy === "clear" ? "Menghapus…" : "Hapus kunci"}
          </button>
        )}
      </div>
      {note && <p role={note.tone === "error" ? "alert" : "status"} className={`text-sm ${note.tone === "error" ? "text-clay" : "text-teal"}`}>{note.text}</p>}
    </section>
  );
}
