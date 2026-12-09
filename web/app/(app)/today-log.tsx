"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

type Log = { date: string; roles: { role: string; lines: string[] }[] };

// Today's work per role, inside Beranda's folded "Aktivitas agent hari ini". Only Agent HR and Agent Kandidat are agents; the others are tools.
export function TodayLog() {
  const [log, setLog] = useState<Log | null>(null);
  useEffect(() => {
    api<Log>("/activity/today").then(setLog, () => setLog(null));
  }, []);
  if (!log) return null;
  return (
    <section aria-labelledby="todaylog" className="flex flex-col gap-3">
      <h3 id="todaylog" className="flex items-center gap-2 font-semibold">
        <span className="ms text-teal" aria-hidden="true">history</span>Log kerja hari ini
      </h3>
      <ul className="grid sm:grid-cols-2 xl:grid-cols-4 gap-3">
        {log.roles.map((r) => (
          <li key={r.role} className="sunk p-4 flex flex-col gap-1 min-w-0">
            <p className="font-semibold">{r.role}</p>
            {r.lines.map((l) => <p key={l} className="text-sm num muted">{l}</p>)}
          </li>
        ))}
      </ul>
    </section>
  );
}
