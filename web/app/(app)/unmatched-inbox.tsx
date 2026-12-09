"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { formatWhen } from "@/lib/time";
import { Help } from "@/components/help";
import { useRealtime } from "@/lib/realtime";

type Message = { id: number; subject: string | null; body: string; at: string; verified: boolean };
type Sender = { channel: "whatsapp" | "email"; sender: string; count: number; last_at: string; verified: boolean; messages: Message[] };
type Page = { senders: Sender[]; total: number; page: number; per_page: number };

const RULE = "Pesan yang tidak ditanggapi agent: dari orang yang bukan kandidat, kandidat yang tidak sedang mengisi form konfirmasi, atau pengirim email yang belum terverifikasi. Pesan dari bukan kandidat dihapus setelah 30 hari.";
const UNVERIFIED = "Pengirim belum terverifikasi: bisa jadi bukan pemilik alamat ini. Agent tidak menanggapinya.";
export const ALL_HREF = "/pesan-belum-dikenali";

function Body({ m }: { m: Message }) {
  return (
    <>
      {m.subject && <p className="text-xs muted break-words">{m.subject}</p>}
      <p className="text-sm break-words whitespace-pre-line">{m.body}</p>
    </>
  );
}

// Messages from numbers or addresses that belong to no candidate, one row per sender, latest first. Beranda shows the
// first `perPage` with a link to all; the full page pages through them. Kept 30 days; HR marks a sender handled.
export function UnmatchedInbox({ canAct, page = 1, perPage = 10, full = false }: { canAct: boolean; page?: number; perPage?: number; full?: boolean }) {
  const [data, setData] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => api<Page>(`/inbox/unmatched?page=${page}&per_page=${perPage}`).then(setData, (e) => full ? setError(apiMessage(e)) : setData(null)), [page, perPage, full]);
  useEffect(() => { load(); }, [load]);
  useRealtime([{ table: "whatsapp_messages" }, { table: "email_messages" }], load); // a new message from a stranger

  async function handled(s: Sender) {
    setError(null);
    try {
      await api(`/inbox/unmatched/${s.channel}/sender/handled`, { method: "POST", body: JSON.stringify({ sender: s.sender }) });
      await load(); // the next sender moves up into this page
    } catch (e) {
      setError(apiMessage(e));
    }
  }

  if (!data) return full && error ? <p role="alert" className="text-sm text-clay">{error}</p> : null;
  if (data.total === 0 && !full) return null;
  const pages = Math.max(1, Math.ceil(data.total / perPage));
  const Heading = full ? "h1" : "h2";
  return (
    <section aria-labelledby="unmatched" className="flex flex-col gap-3">
      <Heading id="unmatched" className={`flex items-center gap-2 font-semibold ${full ? "text-2xl font-bold tracking-tight" : "text-xl"}`}>
        <span className="ms text-clay" aria-hidden="true">mark_chat_unread</span>Pesan belum dikenali
        <span className="chip num">{data.total} pengirim</span>
        <Help text={RULE} />
      </Heading>
      <p className="text-sm muted">Tidak dibalas agent. Dihapus otomatis setelah 30 hari.</p>
      {data.senders.length === 0 ? (
        <p className="card p-4 text-sm muted">{data.total === 0 ? "Tidak ada pesan yang belum dikenali." : "Halaman ini kosong."}</p>
      ) : (
        <ul className="card divide-y rule">
          {data.senders.map((s) => {
            const [m, ...older] = s.messages;
            const channel = s.channel === "whatsapp" ? "WhatsApp" : "email";
            const hidden = s.count - s.messages.length; // beyond the newest the API sends
            return (
              <li key={`${s.channel}:${s.sender}`} className="p-3 sm:p-4 flex flex-wrap items-start gap-3">
                <span className="sunk w-10 h-10 grid place-items-center shrink-0" aria-hidden="true">
                  <span className="ms muted">{s.channel === "whatsapp" ? "chat" : "mail"}</span>
                </span>
                <div className="flex-1 min-w-[200px] flex flex-col gap-1">
                  <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-semibold num break-all">{s.sender}<span className="sr-only"> lewat {channel}</span></span>
                    {s.count > 1 && <span className="chip num">{s.count} pesan</span>}
                    {!s.verified && <span className="chip chip-clay" title={UNVERIFIED}>Belum terverifikasi<span className="sr-only">: {UNVERIFIED}</span></span>}
                    <span className="text-xs muted num">{formatWhen(s.last_at)}</span>
                  </p>
                  {m && <Body m={m} />}
                  {older.length > 0 && (
                    <details className="mt-1">
                      <summary className="cursor-pointer text-sm text-teal font-semibold">{older.length + hidden} pesan sebelumnya</summary>
                      <ul className="mt-2 flex flex-col gap-2 border-l rule pl-3">
                        {older.map((o) => (
                          <li key={o.id} className="flex flex-col gap-0.5">
                            <span className="text-xs muted num">{formatWhen(o.at)}</span>
                            <Body m={o} />
                          </li>
                        ))}
                        {hidden > 0 && <li className="text-xs muted">dan {hidden} pesan lebih lama</li>}
                      </ul>
                    </details>
                  )}
                </div>
                {canAct && (
                  <button type="button" className="btn btn-ghost" onClick={() => handled(s)}>
                    <span className="ms sm" aria-hidden="true">done</span>Tandai sudah ditangani<span className="sr-only">: {s.sender}</span>
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {!full && data.total > data.senders.length && (
        <Link href={ALL_HREF} className="btn btn-ghost self-start">
          Lihat semua {data.total} pengirim<span className="ms sm" aria-hidden="true">arrow_forward</span>
        </Link>
      )}
      {full && pages > 1 && (
        <nav aria-label="Halaman pesan" className="flex flex-wrap items-center gap-3">
          {page > 1 ? <Link href={`${ALL_HREF}?page=${page - 1}`} className="btn btn-ghost"><span className="ms sm" aria-hidden="true">arrow_back</span>Sebelumnya</Link>
            : <span className="btn btn-ghost" aria-disabled="true" style={{ opacity: 0.5 }}><span className="ms sm" aria-hidden="true">arrow_back</span>Sebelumnya</span>}
          <span className="text-sm muted num">Halaman {page} dari {pages}</span>
          {page < pages ? <Link href={`${ALL_HREF}?page=${page + 1}`} className="btn btn-ghost">Berikutnya<span className="ms sm" aria-hidden="true">arrow_forward</span></Link>
            : <span className="btn btn-ghost" aria-disabled="true" style={{ opacity: 0.5 }}>Berikutnya<span className="ms sm" aria-hidden="true">arrow_forward</span></span>}
        </nav>
      )}
      {error && <p role="alert" className="text-sm text-clay">{error}</p>}
    </section>
  );
}
