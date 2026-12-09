"use client";

import { useEffect, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { StatusChip, useReport, type OnStatus, type Status } from "./status";

type Calcom = {
  key_set: boolean;
  length: number;
  source: "pengaturan" | "env" | null;
  webhook_secret_source: "pengaturan" | "env" | null;
};
type Note = { tone: "ok" | "error"; text: string } | null;

// Each opened job gets its own booking page in this Cal.com account, set as its interview link.
export function CalcomForm({ onStatus }: { onStatus: OnStatus }) {
  const [current, setCurrent] = useState<Calcom | null>(null);
  const [key, setKey] = useState("");
  const [length, setLength] = useState("30");
  const [webhookSecret, setWebhookSecret] = useState<string | null>("");
  const [busy, setBusy] = useState<"save" | "test" | "clear" | null>(null);
  const [note, setNote] = useState<Note>(null);
  const [tested, setTested] = useState<{ ok: boolean; username?: string | null } | null>(null);

  useEffect(() => {
    api<Calcom>("/settings/calcom").then((c) => { setCurrent(c); setLength(String(c.length)); }, (e) => setNote({ tone: "error", text: apiMessage(e) }));
  }, []);

  async function save(clearKey = false) {
    const minutes = Number(length);
    if (!Number.isInteger(minutes) || minutes < 10 || minutes > 240) return setNote({ tone: "error", text: "Durasi 10 sampai 240 menit." });
    setBusy(clearKey ? "clear" : "save");
    setNote(null);
    try {
      const c = await api<Calcom>("/settings/calcom", {
        method: "PUT",
        body: JSON.stringify({ api_key: key.trim() || null, clear_key: clearKey, length: minutes,
          ...(webhookSecret === "" ? {} : { webhook_secret: webhookSecret }) }),
      });
      setCurrent(c);
      setKey("");
      setWebhookSecret("");
      setTested(null);
      setNote({ tone: "ok", text: clearKey ? "Kunci dihapus." : "Tersimpan." });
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
      const r = await api<{ username: string | null }>("/settings/calcom/test", { method: "POST" });
      setNote({ tone: "ok", text: `Terhubung ke Cal.com${r.username ? ` sebagai ${r.username}` : ""}.` });
      setTested({ ok: true, username: r.username });
    } catch (e) {
      setTested({ ok: false });
      setNote({ tone: "error", text: apiMessage(e) });
    } finally {
      setBusy(null);
    }
  }

  const status: Status = !current ? (note?.tone === "error" ? { tone: "warn", text: "Gagal dimuat" } : null)
    : tested?.ok ? { tone: "ok", text: `Terhubung${tested.username ? ` · ${tested.username}` : ""}` }
    : tested ? { tone: "warn", text: "Tes gagal" }
    : current.key_set ? { tone: "ok", text: "Siap" } : { tone: "none", text: "Belum diisi" };
  useReport(onStatus, status);

  return (
    <section aria-labelledby="calcom" className="card p-4 sm:p-6 flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="calcom" className="text-lg font-semibold">Jadwal wawancara (Cal.com)</h2>
          <StatusChip status={status} />
        </div>
        <p className="text-sm muted leading-relaxed">
          Saat lowongan dibuka, aplikasi membuat link jadwal wawancara di Cal.com Anda, mengikuti ketersediaan di akun itu.
          Jika kosong, HR mengisi link jadwal wawancara sendiri di lowongan.
        </p>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="calcom-key">Kunci akses Cal.com (API key)</label>
        <input id="calcom-key" type="password" autoComplete="new-password" maxLength={300} className="field"
          placeholder={current?.key_set ? "Tersimpan. Isi hanya untuk mengganti." : "cal_live_…"} value={key} onChange={(e) => setKey(e.target.value)}
          aria-describedby="calcom-key-hint" />
        <p id="calcom-key-hint" className="text-xs muted">Buat di Cal.com: Settings, Developer, API Keys. Disimpan di server dan tidak pernah ditampilkan lagi.</p>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="calcom-length">Durasi wawancara (menit)</label>
        <input id="calcom-length" inputMode="numeric" className="field num max-w-32" value={length} onChange={(e) => setLength(e.target.value)} />
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="calcom-webhook-secret">Secret webhook Cal.com</label>
        <input id="calcom-webhook-secret" type="password" autoComplete="new-password" maxLength={2048} className="field"
          value={webhookSecret ?? ""} disabled={!current || busy !== null}
          placeholder={current?.webhook_secret_source && webhookSecret !== null ? "Terisi. Isi hanya untuk mengganti." : undefined}
          onChange={(e) => setWebhookSecret(e.target.value)} aria-describedby="calcom-webhook-hint" />
        <p id="calcom-webhook-hint" className="text-xs muted">
          {webhookSecret === null ? "Nilai dari server akan dipakai setelah disimpan."
            : "Gunakan secret yang sama di pengaturan webhook Cal.com."}
        </p>
        {current?.webhook_secret_source === "pengaturan" && webhookSecret !== null && (
          <button type="button" className="btn btn-ghost self-start" disabled={busy !== null}
            aria-label="Gunakan nilai dari server untuk secret webhook Cal.com"
            onClick={() => setWebhookSecret(null)}>Gunakan nilai dari server</button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t rule pt-4">
        <button type="button" className="btn btn-primary" disabled={busy !== null || !current} onClick={() => save()}>{busy === "save" ? "Menyimpan…" : "Simpan"}</button>
        <button type="button" className="btn btn-ghost" disabled={busy !== null || !current?.key_set} onClick={test}>
          <span className="ms sm" aria-hidden="true">network_check</span>{busy === "test" ? "Menguji…" : "Tes koneksi"}
        </button>
        {current?.key_set && current.source === "pengaturan" && (
          <button type="button" className="btn btn-clay" disabled={busy !== null} onClick={() => save(true)}>{busy === "clear" ? "Menghapus…" : "Hapus kunci"}</button>
        )}
      </div>
      {note && <p role={note.tone === "error" ? "alert" : "status"} className={`text-sm ${note.tone === "error" ? "text-clay" : "text-teal"}`}>{note.text}</p>}
    </section>
  );
}
