"use client";

import { useEffect, useState } from "react";
import { api, apiMessage } from "@/lib/api";
import { CHANNELS, type ChannelStatus } from "@/lib/channels";
import { formatWhen } from "@/lib/time";
import { StatusChip, useReport, type OnStatus, type Status } from "./status";

const TONE = { true: "ok", false: "warn", null: "none" } as const;

// Whether WhatsApp and email work, from the hourly check; HR can check again now.
export function ChannelsForm({ onStatus }: { onStatus: OnStatus }) {
  const [status, setStatus] = useState<ChannelStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<ChannelStatus>("/channels/status").then(setStatus, (e) => setError(apiMessage(e)));
  }, []);

  async function recheck() {
    setBusy(true);
    setError(null);
    try {
      setStatus(await api<ChannelStatus>("/channels/check", { method: "POST" }));
    } catch (e) {
      setError(apiMessage(e));
    }
    setBusy(false);
  }

  const broken = status ? CHANNELS.filter(([k]) => status[k].ok === false).length : 0;
  const summary: Status = !status ? null : broken ? { tone: "warn", text: `${broken} bermasalah` } : { tone: "ok", text: "Berfungsi" };
  useReport(onStatus, summary);
  return (
    <section id="channels" aria-labelledby="channels-h" className="card p-4 sm:p-6 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="channels-h" className="text-lg font-semibold">Saluran</h2>
        <StatusChip status={summary} />
      </div>
      <p className="text-sm muted leading-relaxed">Dicek otomatis setiap jam. Bila ada yang bermasalah, Beranda menampilkan peringatan dan HR menerima email.</p>
      {status && (
        <ul className="flex flex-col divide-y rule">
          {CHANNELS.map(([k, label]) => (
            <li key={k} className="py-2.5 flex flex-wrap items-start gap-x-3 gap-y-1">
              <span className="font-medium min-w-40">{label}</span>
              <StatusChip status={{ tone: TONE[String(status[k].ok) as keyof typeof TONE], text: status[k].ok ? "Berfungsi" : status[k].ok === false ? "Bermasalah" : "Belum pasti" }} />
              <span className="basis-full text-sm muted">{status[k].detail}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={recheck}>
          <span className="ms sm" aria-hidden="true">refresh</span>{busy ? "Mengecek…" : "Cek sekarang"}
        </button>
        {status && <span className="text-sm muted">Terakhir dicek {formatWhen(status.checked_at)}</span>}
      </div>
      {error && <p role="alert" className="text-sm text-clay">{error}</p>}
    </section>
  );
}
