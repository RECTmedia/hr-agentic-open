"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { apiMessage } from "@/lib/api";
import { cancelCard, confirmCard, type Card } from "@/lib/chat";
import { Evidence } from "@/components/evidence";
import { AiLabel } from "@/components/ai-label";

// What Jalankan does, per card kind (api/app/chat/actions.py EXECUTORS). warn: it sends to or rejects candidates.
const EFFECT: Record<string, { text: string; warn?: boolean }> = {
  reject: { text: "Kandidat masuk ke Kabar penolakan. Belum ada pesan terkirim.", warn: true },
  reject_selected: { text: "Kandidat masuk ke Kabar penolakan. Belum ada pesan terkirim.", warn: true },
  notify_rejections: { text: "Kabar penolakan langsung dikirim ke kandidat. Tidak bisa ditarik kembali.", warn: true },
  request_confirmation: { text: "Form konfirmasi langsung dikirim ke kandidat.", warn: true },
  approve: { text: "Kandidat disetujui dan diundang wawancara. Undangan menunggu bila slot wawancara belum diisi.", warn: true },
  resend_invite: { text: "Pesan langsung dikirim ulang ke kandidat.", warn: true },
  resend_confirmation: { text: "Form konfirmasi langsung dikirim ulang ke kandidat.", warn: true },
  upload_cvs: { text: "CV masuk ke lowongan ini dan langsung dinilai." },
  portal_import: { text: "CV masuk ke lowongan ini dan langsung dinilai." },
  add_to_job: { text: "CV masuk ke lowongan ini dan langsung dinilai." },
  draft_job: { text: "Draf lowongan dibuat. Anda masih bisa mengubahnya sebelum dibuka." },
  edit_checklist: { text: "Checklist draf ini langsung berubah." },
  job_settings: { text: "Pengaturan lowongan langsung berubah." },
  job_status: { text: "Status lowongan langsung berubah." },
  add_contact: { text: "Kontak kandidat langsung disimpan." },
  add_slots: { text: "Slot wawancara langsung ditambahkan. Kandidat yang menunggu jadwal langsung diundang.", warn: true },
  cancel_interview: { text: "Wawancara dibatalkan dan slotnya kosong lagi. Bila digeser, kandidat langsung dikirimi jadwal baru.", warn: true },
  send_message: { text: "Pesan ini langsung dikirim ke kandidat lewat WhatsApp dan/atau email. Tidak bisa ditarik kembali.", warn: true },
  interview_result: { text: "Catatan ditambahkan ke wawancara. Bila ditolak, kandidat masuk ke Kabar penolakan.", warn: true },
  app_settings: { text: "Pengaturan langsung berubah. Nama perusahaan dipakai di email, WhatsApp, dan halaman karier." },
  link_contact: { text: "Nomor atau email ini disimpan sebagai kontak kandidat dan keluar dari Pesan belum dikenali." },
};

// Kinds whose item ids are applications, so a done card links each candidate. add_to_job items are candidates: the
// executor returns the application it made for each in result.apps.
const APPLICATION_ITEMS = new Set([
  "reject", "reject_selected", "notify_rejections", "request_confirmation", "approve", "resend_invite", "resend_confirmation",
  "cancel_interview", "interview_result", "add_contact", "link_contact", "send_message",
]);

function itemLink(card: Card, id: string): { href: string; text: string } | null {
  if (card.status !== "done") return null;
  if (card.kind === "send_message") return { href: `/applications/${id}/percakapan`, text: "Buka percakapan" };
  const app = card.kind === "add_to_job" ? card.result?.apps?.[id] : APPLICATION_ITEMS.has(card.kind) ? id : undefined;
  return app ? { href: `/applications/${app}`, text: "Lihat detail" } : null;
}

// A Kartu keputusan Agent HR prepared. Nothing runs until HR presses Jalankan; the CEO sees it read-only.
// tag: a chip naming where the card came from (Beranda's grid), which also lets the card fill its grid cell.
export function ActionCard({
  card,
  canAct,
  onChange,
  tag,
}: {
  card: Card;
  canAct: boolean;
  onChange: (card: Card) => void;
  tag?: string;
}) {
  const router = useRouter();
  const [working, setWorking] = useState<"confirm" | "cancel" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [out, setOut] = useState<Set<string>>(() => new Set()); // items HR took out of a reject card
  const choosing = canAct && card.status === "pending" && card.kind === "reject";
  const root = useRef<HTMLDivElement>(null);
  const status = useRef<HTMLDivElement>(null);

  // Jalankan also serves "Perbarui status": a confirm on a running card waits for its outcome.
  async function act(kind: "confirm" | "cancel") {
    if (working) return;
    if (kind === "confirm" && choosing && out.size === card.items.length) {
      setError("Semua kandidat dikecualikan. Sisakan minimal satu, atau abaikan kartu.");
      return;
    }
    setWorking(kind);
    setError(null);
    try {
      const next = await (kind === "confirm" ? confirmCard(card.id, choosing ? [...out] : []) : cancelCard(card.id));
      const hadFocus = root.current?.contains(document.activeElement) ?? false;
      flushSync(() => onChange(next));
      // The pressed button is gone once the card moves on: keep focus in the card, on its new status.
      if (hadFocus && !root.current?.contains(document.activeElement)) status.current?.focus();
      if (next.status === "done") router.refresh(); // the board behind the panel shows the change
    } catch (e) {
      setError(apiMessage(e));
    }
    setWorking(null);
  }

  const { done = [], skipped = [], link, error: failure } = card.result ?? {};
  const effect = card.status === "pending" ? EFFECT[card.kind] : undefined;
  const [headline, ...rest] = card.summary.split("\n\n");
  const body = rest.join("\n\n");

  return (
    <div ref={root} className={`${tag ? "w-full p-5" : "max-w-[90%] p-4"} card flex flex-col gap-3`}>
      {tag ? (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <AiLabel>Saran AI</AiLabel>
            <span className="chip chip-lg chip-mark">{tag}</span>
          </div>
          <p className="text-lg break-words">{card.summary}</p>
        </>
      ) : (
        <>
          <p className="flex items-start gap-2 font-semibold break-words">
            <span className="ms text-teal mt-0.5" aria-hidden="true">fact_check</span>
            {headline}
          </p>
          {/* a message or interview notes, exactly as they will be sent or saved */}
          {body && <p className="sunk px-3.5 py-2.5 whitespace-pre-wrap break-words">{body}</p>}
        </>
      )}
      {effect && (
        <p className={`rounded-md px-3 py-2 text-sm flex items-start gap-2 ${effect.warn ? "bg-clay-tint text-clay" : "sunk"}`}>
          <span className="ms sm mt-0.5" aria-hidden="true">info</span>
          <span><span className="sr-only">Jika dijalankan: </span>{effect.text}</span>
        </p>
      )}
      {/* Every item (at most 100): HR confirms what they see. Focusable, so the keyboard can scroll a long list. */}
      {card.examples && card.examples.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <p className="text-sm font-semibold">Contoh, dipilih acak</p>
          <ul className="sunk p-3 flex flex-col gap-1.5">
            {card.examples.map((e) => (
              <li key={e.id} className="text-sm break-words">
                {e.label}
                {e.reason && <span className="muted"> · tidak terpenuhi: {e.reason}</span>}
                {e.evidence ? <> · <Evidence quote={e.evidence} /></> : <span className="muted"> · tidak ada kutipan CV untuk syarat wajib ini</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {card.items.length > 0 && choosing && (
        <fieldset className="min-w-0 flex flex-col gap-1">
          <legend className="text-sm font-semibold">Hapus centang untuk mengecualikan (<span className="num">{card.items.length - out.size}/{card.items.length}</span> dipilih)</legend>
          <ul aria-label="Daftar" tabIndex={0} className="border rule rounded-lg divide-y max-h-64 overflow-y-auto">
            {card.items.map((i) => (
              <li key={i.id} className="px-3">
                <label className="flex items-start gap-2 min-h-11 sm:min-h-8 py-1 cursor-pointer break-words">
                  <input
                    type="checkbox"
                    className="mt-1 shrink-0"
                    checked={!out.has(i.id)}
                    onChange={(e) => setOut((prev) => {
                      const next = new Set(prev);
                      if (e.target.checked) next.delete(i.id); else next.add(i.id);
                      return next;
                    })}
                  />
                  <span>{i.label}</span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
      {card.items.length > 0 && !choosing && (
        <ul aria-label="Daftar" tabIndex={0} className="list-disc pl-5 flex flex-col gap-0.5 max-h-64 overflow-y-auto">
          {card.items.map((i) => {
            const to = itemLink(card, i.id);
            return (
              <li key={i.id} className="break-words">
                {i.label}
                {to && <> · <Link href={to.href} className="font-semibold text-teal underline underline-offset-2">{to.text}<span className="sr-only">: {i.label}</span></Link></>}
              </li>
            );
          })}
        </ul>
      )}

      {/* Always mounted, so a screen reader hears each change; it takes no space until it shows a status. */}
      <div ref={status} tabIndex={-1} role="status" className="flex flex-col gap-1 -mt-3 has-[p]:mt-0">
        {working === "confirm" && <span className="sr-only">Memproses…</span>}
        {card.status === "running" && <p className="muted">Masih diproses…</p>}
        {card.status === "cancelled" && <p className="muted">{card.result?.error ?? "Diabaikan"}</p>}
        {card.status === "failed" && <p className="text-clay">{failure ?? "Terjadi kesalahan"}</p>}
        {card.status === "done" && (
          <>
            <p className="font-semibold">Selesai: {done.length}</p>
            {(card.kind === "upload_cvs" || card.kind === "portal_import") && done.length > 0 && <p>Penilaian dimulai. Tanya saya hasilnya satu menit lagi.</p>}
            {card.kind === "auto_recruit" && (
              <p>Lowongan dibuka dan {done.length} CV dari portal sedang dinilai. Agent menghubungi dan mengundang kandidat sendiri; Anda tinggal mengisi slot wawancara di papan lowongan.</p>
            )}
            {skipped.length > 0 && (
              <>
                <p>Dilewati: {skipped.length}</p>
                <ul className="list-disc pl-5 flex flex-col gap-0.5">
                  {skipped.map((s) => <li key={s.id} className="break-words">{s.label}: {s.reason}</li>)}
                </ul>
              </>
            )}
          </>
        )}
      </div>
      {card.status === "done" && link && (
        <Link href={link} className="btn btn-text self-start" style={{ paddingLeft: 0 }}>
          {["job_status", "auto_recruit", "add_slots"].includes(card.kind) ? "Buka papan lowongan" : "Buka draf lowongan"}
        </Link>
      )}

      {error && <p role="alert" className="text-clay">{error}</p>}
      {/* aria-disabled, not disabled, while a request runs: a disabled button drops keyboard focus. */}
      {canAct && card.status === "pending" && (
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-primary" aria-disabled={!!working} onClick={() => act("confirm")}>
            <span className="ms" aria-hidden="true">play_arrow</span>{working === "confirm" ? "Memproses…" : "Jalankan"}
          </button>
          <button type="button" className="btn btn-ghost" aria-disabled={!!working} onClick={() => act("cancel")}>
            Abaikan
          </button>
        </div>
      )}
      {canAct && card.status === "running" && (
        <button type="button" className="btn btn-ghost self-start" aria-disabled={!!working} onClick={() => act("confirm")}>
          {working ? "Memproses…" : "Perbarui status"}
        </button>
      )}
    </div>
  );
}
