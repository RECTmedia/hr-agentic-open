"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";
import { AiLabel } from "@/components/ai-label";
import { Evidence } from "@/components/evidence";
import { Help } from "@/components/help";

export type CardData = {
  id: string;
  stage: "screening" | "needs_review";
  name: string;
  email: string | null;
  phone: string | null; // E.164: the WhatsApp agent can reach this number
  aiError: "unreadable" | "failed_checks" | null;
  recommendation: "shortlist" | "maybe" | "reject" | null;
  lane: "rekomendasi_kuat" | "perlu_dicek" | "belum_memenuhi";
  outdated: boolean; // scored against an older checklist version
  origin: "portal" | "karir" | "whatsapp" | "email" | null; // arrived by itself (portal, careers page, or a CV sent by chat), no HR upload
  competency: number | null; // part score 1-5; null = not assessed (no evidence), never 0
  experience: number | null;
  overall: number | null; // 0-100 with the job's weights
  coverage: number | null; // percent of the job's weight that was assessed
  potential: "high" | "normal" | "unclear" | null;
  assessed: boolean; // false for legacy screens without part evaluation
  held: string | null; // why the agent did not contact this Perlu dicek candidate by itself
  mustMet: number;
  mustTotal: number;
  missing: string[]; // must-haves the AI found not met
  unknown: string[]; // must-haves unknown or partly met: shown neutrally, never as a minus
  quote: string | null;
  filename: string;
  createdAt: string;
};

const ORIGIN = {
  portal: { label: "Dari portal", icon: "public" },
  karir: { label: "Dari halaman karier", icon: "public" },
  whatsapp: { label: "Dari WhatsApp", icon: "chat" },
  email: { label: "Dari email", icon: "mail" },
} as const;
const SUGGESTION = { shortlist: "Kirim form", maybe: "Pertimbangkan", reject: "Tolak" } as const;
const LANE = {
  rekomendasi_kuat: { label: "Rekomendasi kuat", cls: "chip-teal" },
  perlu_dicek: { label: "Perlu dicek", cls: "" },
  belum_memenuhi: { label: "Belum memenuhi syarat", cls: "chip-clay" },
} as const;

// The first item, then "+N" for the rest; the full list stays in the title and on the detail page.
const firstPlus = (label: string, list: string[], cls: string) =>
  list.length > 0 && (
    <span className={`block text-sm break-words ${cls}`} title={list.length > 1 ? list.join(", ") : undefined}>
      {label}: {list[0]}
      {list.length > 1 && <> <span className="chip">+{list.length - 1}</span><span className="sr-only">: {list.slice(1).join(", ")}</span></>}
    </span>
  );

export function CandidateCard({ card, canAct }: { card: CardData; canAct: boolean }) {
  const router = useRouter();
  const fileInput = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<"shortlist" | "reject" | "rescreen" | "upload" | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Shortlist and reject stay disabled on success: the refresh moves the card out of this column.
  // An upload or a retry keeps the card in place, so it re-enables.
  async function run(kind: NonNullable<typeof busy>, request: () => Promise<unknown>) {
    if (busy) return;
    setBusy(kind);
    setError(null);
    try {
      await request();
      router.refresh();
      if (kind === "upload" || kind === "rescreen") setBusy(null);
    } catch (e) {
      setError(apiMessage(e));
      setBusy(null);
    }
  }

  const act = (action: "shortlist" | "reject" | "rescreen") =>
    run(action, () => api(`/applications/${card.id}/actions`, { method: "POST", body: JSON.stringify({ action }) }));

  function upload(file: File | undefined) {
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    run("upload", () => api(`/applications/${card.id}/cv`, { method: "POST", body }));
    if (fileInput.current) fileInput.current.value = "";
  }

  const err = error && <p role="alert" className="text-xs text-clay">{error}</p>;
  const detail = `/applications/${card.id}`;
  const tryAgain = canAct && (
    <button type="button" className="btn btn-text" disabled={busy !== null} onClick={() => act("rescreen")}>
      <span className="ms sm" aria-hidden="true">refresh</span>
      {busy === "rescreen" ? "Menilai ulang…" : "Nilai ulang CV"}
      <span className="sr-only"> untuk {card.name}</span>
    </button>
  );

  if (card.stage === "screening") {
    return (
      <article className="card p-4 flex flex-col gap-2.5" aria-busy="true">
        <div className="min-w-0">
          <h3 className="text-lg font-medium break-words">{card.name}</h3>
          <p className="text-xs muted">Sedang dinilai</p>
        </div>
        <div className="bar" role="progressbar" aria-label={`Progres penilaian untuk ${card.name}`}><span style={{ width: "60%" }} /></div>
        <p className="text-xs muted">Membaca CV dan menilainya terhadap checklist. Biasanya kurang dari semenit.</p>
      </article>
    );
  }

  if (card.aiError === "unreadable") {
    return (
      <article className="card p-4 flex flex-col gap-2" style={{ borderColor: "var(--clay)" }}>
        <p className="flex items-start gap-1.5 text-sm font-semibold text-clay">
          <span className="ms mt-px" aria-hidden="true">error</span>
          <span className="min-w-0 break-words">{card.filename} tidak bisa dibaca</span>
        </p>
        <p className="text-xs muted">Nilai ulang CV, atau unggah salinan yang lebih jelas.</p>
        {canAct && (
          <div className="flex flex-wrap items-center gap-x-1">
            <input ref={fileInput} type="file" accept=".pdf,image/*" className="sr-only" tabIndex={-1} aria-hidden="true" onChange={(e) => upload(e.target.files?.[0])} />
            {tryAgain}
            <button type="button" className="btn btn-text" disabled={busy !== null} onClick={() => fileInput.current?.click()}>
              <span className="ms sm" aria-hidden="true">upload</span>
              {busy === "upload" ? "Mengunggah…" : "Unggah ulang"}
              <span className="sr-only"> untuk {card.filename}</span>
            </button>
          </div>
        )}
        {err}
      </article>
    );
  }

  if (card.aiError === "failed_checks") {
    return (
      <article className="card p-4 flex flex-col gap-2">
        <h3 className="text-lg font-medium break-words min-w-0">{card.name}</h3>
        <p className="flex items-start gap-1.5 text-xs">
          <span className="ms sm text-clay" aria-hidden="true">warning</span>
          Hasil AI tidak valid, skor disembunyikan. Periksa CV ini sendiri.
        </p>
        <div className="flex flex-wrap items-center gap-x-1">
          <Link href={detail} className="btn btn-text"><span className="ms sm" aria-hidden="true">description</span>Buka CV<span className="sr-only"> untuk {card.name}</span></Link>
          {tryAgain}
        </div>
        {err}
      </article>
    );
  }

  const noEmail = !card.email?.trim() && !card.phone; // no way to reach them: no email and no WhatsApp number

  return (
    <article className="card p-4 flex flex-col gap-2.5">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="flex flex-col gap-1 items-start min-w-0 flex-1">
          <h3 className="text-lg font-medium break-words max-w-full"><Link href={detail} className="inline-flex items-center min-h-6 hover:underline">{card.name}</Link></h3>
          {card.recommendation && <AiLabel>Saran AI: {SUGGESTION[card.recommendation]}</AiLabel>}
          {card.origin && <span className="chip text-xs"><span className="ms sm" aria-hidden="true">{ORIGIN[card.origin].icon}</span>{ORIGIN[card.origin].label}</span>}
        </div>
        <span className={`chip shrink-0 ${LANE[card.lane].cls}`}>{LANE[card.lane].label}</span>
      </div>

      {card.assessed && (
        <p className="text-sm num flex flex-wrap items-center gap-x-1.5 gap-y-1">
          <span>Kompetensi <strong>{card.competency ?? "–"}</strong>{card.competency !== null && "/5"}</span>
          <span aria-hidden="true">·</span>
          <span>Pengalaman <strong>{card.experience ?? "–"}</strong>{card.experience !== null && "/5"}</span>
          <span aria-hidden="true">·</span>
          <span>Skor <strong>{card.overall ?? "–"}</strong>{card.coverage !== null && <span className="muted"> (bobot dinilai {card.coverage}%)</span>}</span>
          <Help text="Dinilai AI terpisah per bagian dari isi CV. “–” berarti tidak ada bukti di CV, bukan nilai rendah. Skor memakai bobot lowongan ini." />
          {card.potential === "high" && <span className="chip chip-teal text-xs"><span className="ms sm" aria-hidden="true">trending_up</span>Potensi tinggi</span>}
        </p>
      )}
      {card.held && (
        <p className="flex items-start gap-1.5 rounded-md px-2 py-1.5 text-sm bg-[color:var(--sunk)]">
          <span className="ms sm mt-0.5" aria-hidden="true">pan_tool</span>
          <span>Tidak dihubungi otomatis: {card.held}</span>
        </p>
      )}
      {card.mustTotal > 0 && (
        <p className={`text-sm num ${card.mustMet === card.mustTotal ? "flex items-center gap-1.5 text-teal font-medium" : ""}`}>
          {card.mustMet === card.mustTotal && <span className="ms sm fill" aria-hidden="true">check_circle</span>}
          Syarat wajib {card.mustMet}/{card.mustTotal}
          {firstPlus("Tidak terpenuhi", card.missing, "text-clay")}
          {firstPlus("Belum diketahui", card.unknown, "muted")}
        </p>
      )}
      {card.quote && <p className="text-sm leading-relaxed"><Evidence quote={card.quote} /></p>}

      {(card.outdated || (card.stage === "needs_review" && !card.assessed)) && (
        <div className="flex flex-wrap items-center gap-x-2 rounded-md px-2 py-1.5 text-sm bg-[color:var(--sunk)]">
          <span className="flex items-center gap-1.5"><span className="ms sm" aria-hidden="true">history</span>{card.outdated ? "Dinilai dengan checklist lama" : "Dinilai sebelum penilaian terpisah"}</span>
          {canAct && (
            <button type="button" className="btn btn-text ml-auto" disabled={busy !== null} onClick={() => act("rescreen")}>
              <span className="ms sm" aria-hidden="true">refresh</span>{busy === "rescreen" ? "Menilai ulang…" : "Nilai ulang CV"}
              <span className="sr-only"> {card.name} dengan checklist terbaru</span>
            </button>
          )}
        </div>
      )}
      {noEmail && (
        <p className="flex items-start gap-1.5 rounded-md px-2 py-1.5 text-sm bg-clay-tint">
          <span className="ms sm text-clay mt-0.5" aria-hidden="true">mail</span>
          <span>Tidak ada email atau nomor WA. <Link href={detail} className="inline-flex items-center min-h-6 font-semibold underline text-clay">Tambah kontak</Link></span>
        </p>
      )}
      {canAct && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 pt-1">
          <button type="button" className="btn btn-primary flex-1" disabled={busy !== null || noEmail} title={noEmail ? "Tambah email atau nomor WA dulu" : undefined} onClick={() => act("shortlist")}>
            <span className="ms" aria-hidden="true">send</span>{busy === "shortlist" ? "Mengirim…" : "Kirim form konfirmasi"}<span className="sr-only"> {card.name}</span>
          </button>
          <button type="button" className="btn btn-text clay" disabled={busy !== null} aria-describedby={`reject-note-${card.id}`} onClick={() => act("reject")}>
            {busy === "reject" ? "Menolak…" : "Tolak"}<span className="sr-only"> {card.name}</span>
          </button>
          <p id={`reject-note-${card.id}`} className="basis-full text-right text-xs muted">Masuk ke Kabar penolakan, belum dikirim</p>
        </div>
      )}
      {err}
    </article>
  );
}
