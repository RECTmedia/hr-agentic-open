"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { CHANNELS, type ChannelStatus } from "@/lib/channels";

// Beranda: a red banner for each channel that is broken now (checked hourly). Nothing when all work.
export function ChannelAlert() {
  const [status, setStatus] = useState<ChannelStatus | null>(null);
  useEffect(() => {
    api<ChannelStatus>("/channels/status").then(setStatus, () => setStatus(null));
  }, []);
  const broken = status ? CHANNELS.filter(([k]) => status[k].ok === false) : [];
  if (broken.length === 0) return null;
  return (
    <section aria-label="Saluran bermasalah" className="flex flex-col gap-2">
      {broken.map(([k, label]) => (
        <div key={k} role="alert" className="rounded-lg border p-4 flex items-start gap-3 bg-clay-tint" style={{ borderColor: "var(--clay)" }}>
          <span className="ms text-clay" aria-hidden="true">error</span>
          <p className="text-sm flex-1 min-w-0">
            <strong>{label} bermasalah.</strong> {status![k].detail}{" "}
            <Link href="/settings#channels" className="font-semibold underline">Lihat status</Link>
          </p>
        </div>
      ))}
    </section>
  );
}
