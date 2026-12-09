"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";

// "Setujui & kirim undangan (N)": one HR click for every Cocok 100% candidate, after taking any out.
export function FitBulk({ items }: { items: { id: string; name: string }[] }) {
  const router = useRouter();
  const [out, setOut] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  if (items.length < 2) return result ? <p role="status" className="text-xs break-words">{result}</p> : null;
  const kept = items.filter((i) => !out.has(i.id));

  async function approveAll() {
    if (busy || kept.length === 0) return;
    setBusy(true);
    setResult(null);
    const failed: string[] = [];
    for (const i of kept) {
      try {
        await api(`/applications/${i.id}/actions`, { method: "POST", body: JSON.stringify({ action: "approve_invite" }) });
      } catch (e) {
        failed.push(`${i.name}: ${apiMessage(e)}`);
      }
    }
    setResult(failed.length ? `${kept.length - failed.length} disetujui dan diundang. Perlu ditangani lagi: ${failed.join("; ")}` : `${kept.length} kandidat disetujui dan diundang.`);
    setBusy(false);
    router.refresh();
  }

  return (
    <fieldset className="min-w-0 bg-teal-tint border border-[var(--teal)] rounded-lg p-4 flex flex-col gap-2">
      <legend className="sr-only">Setujui dan kirim undangan ke kandidat cocok 100%</legend>
      <p className="font-semibold">{items.length} kandidat cocok 100%</p>
      <ul className="flex flex-col">
        {items.map((i) => (
          <li key={i.id}>
            <label className="flex items-start gap-2 min-h-11 sm:min-h-8 py-1 cursor-pointer break-words text-sm">
              <input
                type="checkbox"
                className="mt-1 shrink-0"
                checked={!out.has(i.id)}
                onChange={(e) => setOut((p) => { const n = new Set(p); if (e.target.checked) n.delete(i.id); else n.add(i.id); return n; })}
              />
              <span>{i.name}</span>
            </label>
          </li>
        ))}
      </ul>
      <button type="button" className="btn btn-primary w-full" disabled={busy || kept.length === 0} onClick={approveAll}>
        <span className="ms" aria-hidden="true">check_circle</span>{busy ? "Mengirim…" : `Setujui & kirim undangan (${kept.length})`}
      </button>
      {result && <p role="status" className="text-xs break-words">{result}</p>}
    </fieldset>
  );
}
