"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ActionCard } from "@/components/assistant/action-card";
import { AiLabel } from "@/components/ai-label";
import { Quoted } from "@/components/evidence";
import { api, apiMessage } from "@/lib/api";
import type { Card } from "@/lib/chat";
import { Help } from "@/components/help";

type Today = {
  run: { status: "running" | "done" | "failed"; summary: string | null; finished_at: string | null } | null;
  insights: { needs_review: number; not_booked: number; checklist: string | null };
  cards: Card[];
};

// One decision card on Beranda, counted on the server from the database rows.
export type Decision = { key: string; title: string; job: string; since: string | null; names: string | null; href: string; action: string };

const jam = (iso: string) =>
  new Intl.DateTimeFormat("id-ID", { timeZone: "Asia/Jakarta", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(iso)).replace(":", ".");

// Same checks as lib/fit.ts, in plain words.
const FIT_HELP = "Cocok 100%: CV Rekomendasi kuat, kandidat berminat, gaji yang diminta jelas dan masuk rentang, jawaban sesuai data lowongan, tidak minta bicara dengan HR, dan lowongan sudah punya gaji tertinggi serta lokasi.";

// Chip per kind of decision (the part of Decision.key before ":"), so the card says what it is before the sentence.
// action: the icon before the card's button label.
const KIND: Record<string, { label: string; icon: string; tone: string; action: string; help?: string }> = {
  fit: { label: "Cocok 100%", icon: "verified", tone: "chip-teal", action: "send", help: FIT_HELP },
  slots: { label: "Slot wawancara habis", icon: "event_busy", tone: "chip-clay", action: "event_available" },
  ready: { label: "Sudah menjawab", icon: "mark_email_read", tone: "chip-teal", action: "fact_check" },
  strong: { label: "Rekomendasi kuat", icon: "thumb_up", tone: "chip-teal", action: "send" },
  check: { label: "Perlu dicek", icon: "search", tone: "", action: "fact_check" },
  reject: { label: "Belum memenuhi syarat", icon: "warning", tone: "chip-clay", action: "fact_check" },
  draft: { label: "Perlu dilengkapi", icon: "edit_note", tone: "", action: "checklist" },
};
const CONTACT = { label: "Perlu dihubungi HR", icon: "support_agent", tone: "chip-clay", action: "person" };
const QUICK = new Set(["fit", "slots"]); // the quick wins: their card gets the one primary button

function runChip(run: Today["run"]): { text: string; tone: string } {
  if (!run) return { text: "Cek pagi: belum jalan", tone: "" };
  if (run.status === "running") return { text: "Cek pagi: sedang berjalan", tone: "chip-teal" };
  if (run.status === "failed") return { text: "Cek pagi: tidak selesai", tone: "chip-clay" };
  return { text: `Cek pagi: selesai${run.finished_at ? ` ${jam(run.finished_at)}` : ""}`, tone: "chip-teal" };
}

function useToday() {
  const [today, setToday] = useState<Today | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Today>("/agent/today").then(setToday, (e) => setError(apiMessage(e)));
  }, []);
  return { today, setToday, error };
}

// "Perlu tindakan": the server's decision cards and the cards from today's Cek pagi in one grid, one total.
// Both roles read it; only HR can act.
export function ActionList({ decisions, canAct }: { decisions: Decision[]; canAct: boolean }) {
  const { today, setToday, error } = useToday();
  const [shown, setShown] = useState<Set<string> | null>(null); // cards pending at load stay listed after HR acts
  if (today && !shown) setShown(new Set(today.cards.filter((c) => c.status === "pending").map((c) => c.id)));

  const swap = (next: Card) =>
    setToday((t) => t && { ...t, cards: t.cards.map((c) => (c.id === next.id ? next : c)) });
  const open = (today?.cards ?? []).filter((c) => shown?.has(c.id));
  const pending = open.filter((c) => c.status === "pending").length;
  const total = decisions.length + pending;

  return (
    <section aria-labelledby="decide" className="flex flex-col gap-3">
      <h2 id="decide" className="flex items-center gap-2 text-xl font-semibold">
        <span className="ms muted" aria-hidden="true">assignment_late</span>Perlu tindakan
        <span className="chip num">{total}</span>
      </h2>
      {error && <p role="alert" className="text-sm text-clay">{error}</p>}
      {total === 0 && open.length === 0 ? (
        <p className="card p-4 muted">Tidak ada yang menunggu tindakan Anda.</p>
      ) : (
        <ul className="grid md:grid-cols-2 gap-4">
          {decisions.map((d) => {
            const kind = d.key.split(":")[0];
            const k = KIND[kind] ?? CONTACT; // the rest are "contact-<state>"
            const quick = canAct && QUICK.has(kind);
            return (
              <li key={d.key} className={`card p-5 flex flex-col gap-2 min-w-0 ${quick ? "border-l-4! border-l-[color:var(--teal)]!" : ""}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className={`chip ${k.tone}`}>
                    <span className="ms sm" aria-hidden="true">{k.icon}</span>{k.label}
                    {k.help && <Help text={k.help} />}
                  </span>
                  <span className="text-sm muted break-words">{d.job}{d.since && <span className="num"> · {d.since}</span>}</span>
                </div>
                <p className={`break-words num ${quick ? "text-xl font-bold" : "text-lg font-medium"}`}>{d.title}</p>
                {d.names && <p className="text-sm muted break-words">{d.names}</p>}
                {!(!canAct && d.key.startsWith("draft:")) && ( // a CEO can't open a draft job
                  <Link href={d.href} className={`btn ${quick ? "btn-primary" : "btn-ghost"} self-start mt-4`}>
                    <span className="ms" aria-hidden="true">{canAct ? k.action : "visibility"}</span>{canAct ? d.action : "Lihat"}
                    <span className="sr-only">: {d.title}, {d.job}</span>
                  </Link>
                )}
              </li>
            );
          })}
          {open.map((c) => (
            <li key={c.id} className="min-w-0 flex">
              <ActionCard card={c} canAct={canAct} onChange={swap} tag="Cek pagi" />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// "Aktivitas agent hari ini", folded: Cek pagi status and numbers in the summary line; the AI summary, Catatan
// checklist and whatever the page passes (log, compact Tim Agent) inside.
export function MorningSummary({ children }: { children?: React.ReactNode }) {
  const { today, error } = useToday();
  const { run, insights, cards } = today ?? {};
  const chip = runChip(run ?? null);

  return (
    // The link sits outside <summary> (a link inside it is unreachable for many screen readers), pinned to its row from sm up.
    <div className="card px-4 py-3 relative flex flex-col items-start">
    <details className="group w-full">
      <summary className="cursor-pointer list-none [&::-webkit-details-marker]:hidden rounded min-h-11 flex flex-wrap items-center gap-2 sm:pr-44 focus-visible:outline-2 focus-visible:outline-offset-2">
        <span className="ms muted transition-transform group-open:rotate-180" aria-hidden="true">expand_more</span>
        <span className="text-lg font-bold">Aktivitas agent hari ini</span>
        {today && <span className={`chip num ${chip.tone}`}>{chip.text}</span>}
        {cards && <span className="chip num bg-mark"><span className="ms sm" aria-hidden="true">auto_awesome</span>{cards.length} kartu disiapkan</span>}
      </summary>

      <div className="mt-3 flex flex-col gap-4">
        {/* Always mounted, so a screen reader hears the loading and failed states. */}
        <div role="status" aria-live="polite" className="flex flex-col gap-3 empty:hidden">
          {!today && !error && <p className="muted">Memuat ringkasan…</p>}
          {run?.status === "failed" && <p className="muted">Cek pagi tadi tidak selesai. Angka di Beranda tetap terbaru.</p>}
        </div>
        {error && <p role="alert" className="text-clay">{error}</p>}

        {run?.status === "done" && (
          <div className="sunk p-4 flex flex-col items-start gap-2">
            <AiLabel>Ringkasan AI</AiLabel>
            <p className="whitespace-pre-line break-words"><Quoted text={run.summary ?? ""} /></p>
          </div>
        )}

        {insights && (
          <div className="sunk p-4 flex flex-col gap-2 min-w-0">
            <h3 className="flex items-center gap-2 text-sm font-semibold">
              <span className="ms text-teal" aria-hidden="true">rule</span>Catatan checklist
            </h3>
            <p className="num break-words">
              {insights.checklist ? <Quoted text={insights.checklist} /> : "Tidak ada yang perlu ditandai."}
            </p>
          </div>
        )}

        {children}
      </div>
    </details>
    <Link href="/agents" className="btn btn-text text-[15px]! sm:absolute sm:right-4 sm:top-[18px]">
      Buka Tim Agent<span className="ms sm" aria-hidden="true">arrow_forward</span>
    </Link>
    </div>
  );
}
