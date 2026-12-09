"use client";

import { useEffect, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { StatusChip, useReport, type OnStatus, type Status } from "./status";

type Ai = {
  model: string;
  key_set: boolean;
  input_usd_per_m: number;
  output_usd_per_m: number;
  structured_method: "json_schema" | "function_calling";
  source: "pengaturan" | "env";
};
type Note = { tone: "ok" | "error"; text: string } | null;

const price = (v: string) => (v.trim() === "" ? null : Number(v.replace(",", ".")));

// The OpenRouter model and key every AI step uses (screening, briefs, Agent HR, Agent Kandidat).
export function AiForm({ onStatus }: { onStatus: OnStatus }) {
  const [current, setCurrent] = useState<Ai | null>(null);
  const [model, setModel] = useState("");
  const [key, setKey] = useState("");
  const [inPrice, setInPrice] = useState("");
  const [outPrice, setOutPrice] = useState("");
  const [method, setMethod] = useState<Ai["structured_method"]>("json_schema");
  const [busy, setBusy] = useState<"save" | "test" | "clear" | null>(null);
  const [note, setNote] = useState<Note>(null);
  const [tested, setTested] = useState<boolean | null>(null); // the last Tes model since the page loaded or a save

  function show(a: Ai) {
    setCurrent(a);
    setModel(a.model);
    setInPrice(String(a.input_usd_per_m));
    setOutPrice(String(a.output_usd_per_m));
    setMethod(a.structured_method);
  }

  useEffect(() => {
    api<Ai>("/settings/ai").then(show, (e) => setNote({ tone: "error", text: apiMessage(e) }));
  }, []);

  async function save(clearKey = false) {
    const [i, o] = [price(inPrice), price(outPrice)];
    if ([i, o].some((n) => n !== null && (Number.isNaN(n) || n < 0))) {
      setNote({ tone: "error", text: "Harga harus angka, misalnya 2 atau 0,5." });
      return;
    }
    setBusy(clearKey ? "clear" : "save");
    setNote(null);
    try {
      const a = await api<Ai>("/settings/ai", {
        method: "PUT",
        body: JSON.stringify({
          model: model.trim(), api_key: key.trim() || null, clear_key: clearKey,
          input_usd_per_m: i, output_usd_per_m: o, structured_method: method,
        }),
      });
      const newModel = current !== null && a.model !== current.model;
      const samePrices = current !== null && a.input_usd_per_m === current.input_usd_per_m && a.output_usd_per_m === current.output_usd_per_m;
      show(a);
      setKey("");
      setTested(null);
      setNote({
        tone: "ok",
        text: clearKey ? "Kunci dihapus. Memakai kunci dari server."
          : `Tersimpan. Langkah AI berikutnya memakai model ini.${newModel && samePrices ? " Periksa juga harganya di Pengaturan lanjutan agar laporan Biaya AI tepat." : ""}`,
      });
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
      const r = await api<{ model: string }>("/settings/ai/test", { method: "POST" });
      setNote({ tone: "ok", text: `Model ${r.model} menjawab. Kunci dan model siap dipakai.` });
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
    : current.key_set ? { tone: "ok", text: "Siap" } : { tone: "warn", text: "Kunci belum diisi" };
  useReport(onStatus, status);

  return (
    <section aria-labelledby="ai" className="card p-4 sm:p-6 flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="ai" className="text-lg font-semibold">Model AI</h2>
          <StatusChip status={status} />
        </div>
        <p className="text-sm muted leading-relaxed">
          Dipakai untuk semua langkah AI: menilai CV, menyusun checklist dan bahan wawancara, Agent HR, dan Agent Kandidat.
          Jika kunci akses kosong, langkah AI gagal.
        </p>
        {current?.source === "env" && <p className="text-sm muted">Saat ini memakai model dari server. Isi di sini untuk menggantinya.</p>}
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="ai-model">ID model</label>
        <input id="ai-model" autoComplete="off" spellCheck={false} maxLength={200} className="field num"
          placeholder="openai/gpt-6-luna" value={model} onChange={(e) => setModel(e.target.value)} aria-describedby="ai-model-hint" />
        <p id="ai-model-hint" className="text-xs muted">Salin dari halaman model di openrouter.ai. Jika kosong, memakai model dari server. Setelah mengganti model, jalankan Tes model.</p>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="ai-key">Kunci akses (API key)</label>
        <input id="ai-key" type="password" autoComplete="new-password" maxLength={300} className="field"
          placeholder={current?.key_set ? "Tersimpan. Isi hanya untuk mengganti." : "sk-or-…"}
          value={key} onChange={(e) => setKey(e.target.value)} aria-describedby="ai-key-hint" />
        <p id="ai-key-hint" className="text-xs muted">Dari akun openrouter.ai. Disimpan di server dan tidak pernah ditampilkan lagi.</p>
      </div>

      <details className="text-sm">
        <summary className="cursor-pointer min-h-11 flex flex-col justify-center rounded focus-visible:outline-2 focus-visible:outline-offset-2">
          <span className="font-semibold">Pengaturan lanjutan</span>
          <span className="text-xs muted">Harga model dan cara meminta jawaban terstruktur</span>
        </summary>
        <div className="flex flex-col gap-4 pt-2">
          <fieldset className="min-w-0 flex flex-col gap-1.5">
            <legend className="text-[13px] font-semibold mb-1">Harga model per 1 juta token (USD)</legend>
            <div className="grid grid-cols-2 gap-3">
              <div className="flex flex-col gap-1">
                <label htmlFor="ai-in" className="font-normal text-xs muted">Input</label>
                <input id="ai-in" inputMode="decimal" className="field num" value={inPrice} onChange={(e) => setInPrice(e.target.value)} />
              </div>
              <div className="flex flex-col gap-1">
                <label htmlFor="ai-out" className="font-normal text-xs muted">Output</label>
                <input id="ai-out" inputMode="decimal" className="field num" value={outPrice} onChange={(e) => setOutPrice(e.target.value)} />
              </div>
            </div>
            <p className="text-xs muted">Dipakai untuk laporan Biaya AI. Lihat harganya di halaman model OpenRouter.</p>
          </fieldset>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="ai-method">Cara meminta jawaban terstruktur</label>
            <select id="ai-method" className="field" value={method} onChange={(e) => setMethod(e.target.value as Ai["structured_method"])}>
              <option value="json_schema">json_schema (bawaan)</option>
              <option value="function_calling">function_calling</option>
            </select>
            <p className="text-xs muted">Pilih function_calling hanya kalau Tes model atau penilaian CV gagal dengan model ini.</p>
          </div>
        </div>
      </details>

      <div className="flex flex-wrap items-center gap-2 border-t rule pt-4">
        <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => save()}>
          {busy === "save" ? "Menyimpan…" : "Simpan"}
        </button>
        <button type="button" className="btn btn-ghost" disabled={busy !== null || !current?.key_set} onClick={test}>
          <span className="ms sm" aria-hidden="true">network_check</span>{busy === "test" ? "Menguji…" : "Tes model"}
        </button>
        {current?.key_set && current.source === "pengaturan" && (
          <button type="button" className="btn btn-clay" disabled={busy !== null} onClick={() => save(true)}>
            {busy === "clear" ? "Menghapus…" : "Hapus kunci"}
          </button>
        )}
      </div>
      {note && <p role={note.tone === "error" ? "alert" : "status"} className={`text-sm ${note.tone === "error" ? "text-clay" : "text-teal"}`}>{note.text}</p>}
    </section>
  );
}
