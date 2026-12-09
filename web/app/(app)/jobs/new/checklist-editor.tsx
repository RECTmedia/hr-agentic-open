"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, apiMessage, type ApiError } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

export type Item = {
  id: string;
  kind: "must" | "nice" | "flexible" | "experience" | "interview";
  text: string;
  inferred?: boolean; // on a must: the AI read it into the text; HR placing or adding an item takes it over
  min_years: number | null;
  interview_question: string | null;
};
export type Checklist = { items: Item[]; excluded: { text: string; reason: string }[] };

const PREFIX = { must: "m", nice: "n", flexible: "f", experience: "e", interview: "i" } as const;

function nextId(items: Item[], kind: Item["kind"]) {
  const p = PREFIX[kind];
  const max = Math.max(0, ...items.filter((i) => i.id.startsWith(p)).map((i) => Number(i.id.slice(1)) || 0));
  return `${p}${max + 1}`;
}

const rowBtn = "btn btn-text";
const GROUP = { must: "Syarat wajib", nice: "Nilai tambah", flexible: "Fleksibel" } as const;
type Editable = keyof typeof GROUP;

export function ChecklistEditor({ jobId, initial, beforeSave }: { jobId: string; initial: Checklist; beforeSave?: () => Promise<void> }) {
  const router = useRouter();
  const [items, setItems] = useState(initial.items);
  const [busy, setBusy] = useState<"save" | "lock" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [locked409, setLocked409] = useState(false);
  const [saved, setSaved] = useState(false);
  const [unfair, setUnfair] = useState<string[]>([]);
  const [confirmLock, setConfirmLock] = useState(false);

  const edit = (fn: (items: Item[]) => Item[]) => {
    setItems(fn);
    setSaved(false);
  };
  const setKind = (id: string, kind: Item["kind"]) => edit((a) => a.map((i) => (i.id === id ? { ...i, kind, inferred: false } : i)));
  const setYears = (id: string, n: number) => edit((a) => a.map((i) => (i.id === id ? { ...i, min_years: n } : i)));
  const remove = (id: string) => edit((a) => a.filter((i) => i.id !== id));
  const add = (kind: Editable, text: string) =>
    edit((a) => [...a, { id: nextId(a, kind), kind, text, min_years: null, interview_question: null }]);

  async function put() {
    await api(`/jobs/${jobId}/checklist`, { method: "PUT", body: JSON.stringify({ checklist: { items, excluded: initial.excluded } }) });
    setUnfair([]);
  }

  async function run(kind: "save" | "lock") {
    setBusy(kind);
    setError(null);
    setSaved(false);
    try {
      await beforeSave?.();
      await put();
      if (kind === "lock") {
        await api(`/jobs/${jobId}/lock`, { method: "POST" });
        router.push(`/jobs/${jobId}`);
        return; // stay busy until the page changes
      }
      setSaved(true);
    } catch (e) {
      const err = e as ApiError;
      const list = (err.detail as { unfair?: unknown } | undefined)?.unfair;
      if (err.status === 422 && Array.isArray(list)) {
        setUnfair(list as string[]);
        setError("Beberapa poin tidak boleh dipakai untuk penilaian. Hapus poin tersebut, lalu coba lagi.");
      } else if (err.status === 409) {
        setLocked409(true);
        setError("Lowongan ini sudah dikunci, jadi checklist-nya tidak bisa diubah.");
      } else {
        setError(apiMessage(e));
      }
    }
    setBusy(null);
  }

  const of = (k: Item["kind"]) => items.filter((i) => i.kind === k);
  const flag = (i: Item) =>
    unfair.includes(i.text) && (
      <p className="text-sm text-clay font-semibold" role="note">
        Poin ini menilai pribadi, bukan kemampuan. Hapus untuk lanjut.
      </p>
    );

  const removeBtn = (i: Item) => (
    <button type="button" className={`${rowBtn} clay shrink-0`} onClick={() => remove(i.id)}>
      <span className="ms sm" aria-hidden="true">delete</span>Hapus<span className="sr-only">: {i.text}</span>
    </button>
  );

  const editable = (kind: Editable, title: string, others: Editable[]) => (
    <div className="flex flex-col gap-2">
      <h3 className="flex items-center gap-2 text-lg font-semibold">
        {title} <span className="num">({of(kind).length})</span>
        <span className="ml-auto text-sm font-normal muted">Bisa diubah</span>
      </h3>
      {of(kind).length > 0 && (
        <ul className="flex flex-col divide-y rule border rule rounded-lg">
          {of(kind).map((i) => (
            <li key={i.id} className={`flex flex-col gap-1 px-3 py-2.5 text-sm ${unfair.includes(i.text) ? "bg-clay-tint" : ""}`}>
              {/* Rows with a years input wrap below sm so the text keeps a usable width. */}
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="min-w-0 break-words flex-1 basis-40">
                  {i.text}
                  {i.kind === "must" && i.inferred && (
                    <span className="chip ml-2 align-middle" title="Teks lowongan tidak menyebutnya wajib secara jelas. Kandidat yang belum memenuhinya tidak otomatis masuk Belum memenuhi; HR yang memastikan.">
                      Disimpulkan AI
                    </span>
                  )}
                </span>
                {i.min_years !== null && (
                  <label className="flex items-center gap-1.5 font-normal muted">
                    Minimal tahun
                    <input
                      type="number"
                      min={0}
                      max={60}
                      className="field num text-center"
                      style={{ width: 64, padding: 4 }}
                      value={i.min_years}
                      onChange={(e) => setYears(i.id, Math.min(60, Math.max(0, parseInt(e.target.value, 10) || 0)))}
                    />
                  </label>
                )}
                {others.map((other) => (
                  <button key={other} type="button" className={`${rowBtn} shrink-0`} onClick={() => setKind(i.id, other)}>
                    Pindah ke {GROUP[other]}<span className="sr-only">: {i.text}</span>
                  </button>
                ))}
                {removeBtn(i)}
              </div>
              {flag(i)}
            </li>
          ))}
        </ul>
      )}
      <AddRow label={{ must: "Tambah syarat wajib…", nice: "Tambah nilai tambah…", flexible: "Tambah syarat fleksibel…" }[kind]} onAdd={(t) => add(kind, t)} />
    </div>
  );

  const cards = (kind: "experience" | "interview", title: string, hint?: string) =>
    of(kind).length > 0 && (
      <div className="flex flex-col gap-2">
        <h3 className="flex items-center gap-2 text-lg font-semibold">
          {title}
          {hint && <span className="text-xs font-normal muted">{hint}</span>}
        </h3>
        <ul className="grid sm:grid-cols-2 gap-2 text-sm">
          {of(kind).map((i) => (
            <li key={i.id} className={`px-3 py-2.5 flex flex-col gap-1 ${unfair.includes(i.text) ? "bg-clay-tint rounded-lg" : "sunk"}`}>
              <div className="flex items-start gap-2">
                <div className="flex-1 min-w-0 break-words">
                  <p className={kind === "interview" ? "font-semibold" : ""}>{i.text}</p>
                  {kind === "interview" && i.interview_question && <p className="muted">&ldquo;{i.interview_question}&rdquo;</p>}
                </div>
                {removeBtn(i)}
              </div>
              {flag(i)}
            </li>
          ))}
        </ul>
      </div>
    );

  return (
    <>
      {initial.excluded.map((x, n) => (
        <div key={n} className="flex items-start gap-3 rounded-lg border p-3.5 bg-clay-tint" style={{ borderColor: "var(--clay)" }} role="note">
          <span className="ms text-clay" aria-hidden="true">warning</span>
          <p className="text-sm">
            <strong>Tidak dinilai: &ldquo;{x.text}&rdquo;.</strong> {x.reason}
          </p>
        </div>
      ))}

      {editable("must", "Syarat wajib", ["nice", "flexible"])}
      {editable("nice", "Nilai tambah", ["must", "flexible"])}
      {editable("flexible", "Fleksibel (bisa ditukar atau dipelajari)", ["must", "nice"])}
      {(of("experience").length > 0 || of("interview").length > 0) && (
        <p className="border-t rule pt-4 text-sm muted">Otomatis dari profil · hanya bisa dihapus</p>
      )}
      {cards("experience", "Pengalaman serupa (dari profil kandidat ideal)")}
      {cards("interview", "Ditanyakan saat wawancara")}

      {/* In the flow at the end of the checklist, not a fixed bar: a fixed bar covered the last items. */}
      <div className="border-t rule pt-4 flex flex-wrap items-center justify-end gap-x-3 gap-y-2">
          <div className="text-sm w-full sm:w-auto sm:mr-auto" aria-live="polite">
            {error ? (
              <p role="alert" className="text-clay font-semibold">
                {error}{" "}
                {locked409 && <Link href={`/jobs/${jobId}`} className="underline">Buka lowongan</Link>}
              </p>
            ) : saved ? (
              <p className="text-teal font-semibold">Draf tersimpan.</p>
            ) : (
              <p className="muted flex items-center gap-1.5">
                <span className="ms sm" aria-hidden="true">info</span>Setelah dikunci, checklist tidak bisa diubah.
              </p>
            )}
          </div>
          <button type="button" className="btn btn-ghost" disabled={busy !== null} onClick={() => run("save")}>
            <span className="ms" aria-hidden="true">save</span>
            {busy === "save" ? "Menyimpan…" : "Simpan draf"}
          </button>
          <Dialog open={confirmLock} onOpenChange={setConfirmLock}>
            <DialogTrigger render={<button type="button" className="btn btn-primary" disabled={busy !== null || items.length === 0} />}>
              <span className="ms" aria-hidden="true">lock</span>
              {busy === "lock" ? "Mengunci…" : "Kunci & buka lowongan"}
            </DialogTrigger>
            <DialogContent>
              <DialogHeader>
                <DialogTitle className="text-lg font-bold">Kunci dan buka lowongan?</DialogTitle>
                <DialogDescription>Checklist tidak bisa diubah lagi, dan lowongan tampil di halaman karier.</DialogDescription>
              </DialogHeader>
              <div className="flex justify-end gap-2">
                <button type="button" className="btn btn-ghost" onClick={() => setConfirmLock(false)}>Batal</button>
                {/* Closes first: progress and any error show in this footer, as for Simpan draf. */}
                <button type="button" className="btn btn-primary" onClick={() => { setConfirmLock(false); run("lock"); }}>Kunci & buka lowongan</button>
              </div>
            </DialogContent>
          </Dialog>
      </div>
    </>
  );
}

function AddRow({ label, onAdd }: { label: string; onAdd: (text: string) => void }) {
  const [text, setText] = useState("");
  return (
    <form
      className="flex items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) onAdd(text.trim());
        setText("");
      }}
    >
      <input aria-label={label.replace("…", "")} placeholder={label} className="field" value={text} onChange={(e) => setText(e.target.value)} />
      <button type="submit" className="btn btn-ghost" disabled={!text.trim()}>Tambah</button>
    </form>
  );
}
