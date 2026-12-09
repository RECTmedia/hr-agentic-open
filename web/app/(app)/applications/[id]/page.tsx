import { WorkTrail } from "@/components/work-trail";
import { MessageList } from "@/components/message-list";
import { loadConversation } from "@/lib/conversation";
import { Suspense } from "react";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { AiLabel } from "@/components/ai-label";
import { createClient } from "@/lib/supabase/server";
import { displayName, initials, type Screen } from "@/lib/screen";
import { stageOf } from "@/lib/stages";
import { formatWhen } from "@/lib/time";
import { rupiah } from "@/lib/money";
import type { Checklist } from "../../jobs/new/checklist-editor";
import { RefreshWhile } from "../../jobs/[id]/refresh-while";
import { LiveRefresh } from "@/lib/realtime";
import { AddContactDialog } from "./add-contact-dialog";
import { CvPreview } from "./cv-preview";
import { AssessmentPanel } from "./assessment-panel";
import { HELD, weightsFor } from "@/lib/assessment";

export const metadata = { title: "Kandidat" };
import { DecisionButtons } from "./decision-buttons";

const STATUS = {
  met: { label: "Terpenuhi", icon: "check_circle", chip: "chip chip-teal", fill: true },
  partly: { label: "Sebagian", icon: "timelapse", chip: "chip chip-mark", fill: false },
  unknown: { label: "Belum diketahui", icon: "help", chip: "chip", fill: false },
  not_met: { label: "Tidak terpenuhi", icon: "cancel", chip: "chip chip-clay", fill: true },
} as const;

const SUGGESTION = { shortlist: "Kirim form", maybe: "Pertimbangkan", reject: "Tolak" } as const;

const panel = "card p-5 flex flex-col gap-3 min-w-0";
const h2 = "flex items-center gap-2 text-lg font-semibold";
const UNKNOWN_HINT = "Belum diketahui = tidak disebut di CV, tidak mengurangi nilai.";

async function Detail({ params }: { params: PageProps<"/applications/[id]">["params"] }) {
  const { id } = await params;
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");

  const [profileRes, appRes, eventsRes, interviewRes] = await Promise.all([
    supabase.from("profiles").select("role").eq("id", auth.user.id).single(),
    supabase
      .from("applications")
      .select("id, job_id, stage, contact_state, cv_filename, cv_mime, screen, overall_score, weight_coverage, eligibility, recommendation, ai_error, decision_note, candidates(name, email, phone, phone_e164), jobs(title, checklist, seniority, weights), confirmations(responded_at, interest, salary_raw, salary_min, salary_max, domicile, start_date_text, availability, note, wants_hr)")
      .eq("id", id)
      .maybeSingle(),
    supabase.from("stage_events").select("to_stage, by_user, at").eq("application_id", id).order("at").order("id"),
    supabase.from("interviews").select("id", { count: "exact", head: true }).eq("application_id", id),
  ]);
  if (profileRes.error || appRes.error || eventsRes.error || interviewRes.error) throw new Error("Gagal memuat kandidat ini");
  const recent = appRes.data ? await loadConversation(supabase, appRes.data.candidates?.phone_e164, appRes.data.candidates?.email, 5) : [];
  const app = appRes.data;
  if (!app) notFound();
  // Fail closed: only a known HR role gets actions; anything else is read-only.
  const canWrite = profileRes.data.role === "hr";

  const byIds = [...new Set((eventsRes.data ?? []).flatMap((e) => (e.by_user ? [e.by_user] : [])))];
  const people = byIds.length ? (await supabase.from("profiles").select("id, full_name").in("id", byIds)).data ?? [] : [];
  const nameOf = (uid: string | null) => (uid ? people.find((p) => p.id === uid)?.full_name?.trim() || "HR" : "Otomatis");

  const name = displayName(app.screen, app.candidates?.name, app.cv_filename);
  // "not contacted automatically" is shown with the assessment; the answers section keeps the agent's decisions
  const held = app.decision_note?.startsWith(HELD) ? app.decision_note.slice(HELD.length) : null;
  const decisionNote = held ? null : app.decision_note;
  const email = app.candidates?.email?.trim() || null;
  const phone = app.candidates?.phone?.trim() || null;
  const reachablePhone = !!app.candidates?.phone_e164; // a number the WhatsApp agent can use
  const stage = stageOf(app.stage);
  const items = (app.jobs?.checklist as unknown as Checklist | null)?.items ?? [];
  const scored = items.filter((i) => i.kind !== "interview");
  const interview = items.filter((i) => i.kind === "interview");
  const results = (app.screen as Screen | null)?.results ?? [];
  const resultOf = (itemId: string) => results.find((r) => r.item_id === itemId);
  const statusOf = (itemId: string) => {
    const s = resultOf(itemId)?.status;
    return STATUS[s as keyof typeof STATUS] ? (s as keyof typeof STATUS) : "unknown";
  };
  const count = (s: keyof typeof STATUS) => scored.filter((i) => statusOf(i.id) === s).length;

  const noResults =
    app.ai_error === "unreadable" ? "CV tidak bisa dibaca, jadi belum ada hasil. Pilih “Nilai ulang CV”, atau unggah salinan yang lebih jelas dari papan lowongan."
    : app.ai_error === "failed_checks" ? "Hasil AI tidak valid, skor disembunyikan. Periksa CV ini sendiri."
    : app.stage === "screening" || !app.screen ? "Masih dinilai. Hasil muncul di sini setelah selesai."
    : null;

  return (
    <>
      <LiveRefresh watch={[
        { table: "applications", filter: `id=eq.${app.id}` }, { table: "confirmations", filter: `application_id=eq.${app.id}` },
        { table: "interviews", filter: `application_id=eq.${app.id}` }, { table: "stage_events", filter: `application_id=eq.${app.id}` },
        { table: "whatsapp_messages" }, { table: "email_messages" },
      ]} />
      <RefreshWhile active={app.stage === "screening"} />
      <main className="max-w-7xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-6">
        <nav aria-label="Jejak halaman" className="text-sm muted">
          <Link href="/jobs" className="inline-flex items-center min-h-6 hover:underline">Lowongan</Link> /{" "}
          <Link href={`/jobs/${app.job_id}`} className="inline-flex items-center min-h-6 hover:underline">{app.jobs?.title ?? "Lowongan"}</Link> /{" "}
          <span className="font-semibold text-[color:var(--ink)]" aria-current="page">{name}</span>
        </nav>

        <section className="card p-5 flex flex-wrap items-start gap-5">
          <span className="w-14 h-14 shrink-0 rounded-lg grid place-items-center text-lg font-bold bg-teal-tint text-teal border rule" aria-hidden="true">{initials(name)}</span>
          <div className="flex-1 min-w-0 basis-60 flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h1 id="candidate-name" tabIndex={-1} className="text-2xl font-bold tracking-tight break-words min-w-0 outline-none">{name}</h1>
              <span className={app.stage === "shortlisted" ? "chip chip-teal" : "chip"}><span className="ms sm" aria-hidden="true">{stage.icon}</span>{app.stage === "rejected" && app.contact_state === "unreachable" ? "Ditolak, tidak bisa dihubungi" : stage.label}</span>
            </div>
            {/* Own row, so the AI suggestion never reads as the stage. */}
            {app.recommendation && <p><AiLabel>Saran AI: {SUGGESTION[app.recommendation as keyof typeof SUGGESTION] ?? app.recommendation}</AiLabel></p>}
            <p className="text-sm muted flex flex-wrap items-center gap-x-4 gap-y-1">
              <span className="flex items-center gap-1 min-w-0"><span className="ms sm" aria-hidden="true">mail</span><span className="break-all">{email ?? "Belum ada email"}</span></span>
              {!email && canWrite && <AddContactDialog applicationId={app.id} name={name} kind="email" />}
              {phone && <span className="flex items-center gap-1"><span className="ms sm" aria-hidden="true">call</span>{phone}</span>}
              {!reachablePhone && canWrite && <AddContactDialog applicationId={app.id} name={name} kind="phone" />}
            </p>
            {(interviewRes.count ?? 0) > 0 && (
              <Link href={`/applications/${app.id}/brief`} className="btn btn-text self-start" style={{ paddingLeft: 0 }}>
                <span className="ms sm" aria-hidden="true">description</span>Bahan wawancara
              </Link>
            )}
          </div>
          {canWrite && (app.stage === "needs_review" || app.stage === "shortlisted") && (
            <DecisionButtons
              applicationId={app.id}
              shortlisted={app.stage === "shortlisted"}
              canShortlist={email !== null || reachablePhone}
              canRetry={app.stage === "needs_review" && (!!app.ai_error || (!!app.screen && !(app.screen as Screen).evaluation))}
            />
          )}
        </section>

        <div className="grid grid-cols-[minmax(0,1fr)] lg:grid-cols-[repeat(2,minmax(0,1fr))] gap-6 items-start">
          <CvPreview applicationId={app.id} name={name} mime={app.cv_mime} />

          <div className="flex flex-col gap-6 min-w-0">
            {!noResults && (
              <AssessmentPanel
                screen={app.screen as Screen | null}
                weights={weightsFor(app.jobs?.seniority ?? null, app.jobs?.weights ?? null)}
                overall={app.overall_score}
                coverage={app.weight_coverage}
                eligibility={app.eligibility}
                held={held}
                suggestion={app.recommendation ? (SUGGESTION[app.recommendation as keyof typeof SUGGESTION] ?? app.recommendation) : null}
              />
            )}

            <section aria-labelledby="results" className={panel}>
              <h2 id="results" className={h2}>Hasil checklist</h2>
              {!noResults && scored.length > 0 && (
                <>
                  <ul className="grid grid-cols-2 2xl:grid-cols-4 gap-2" aria-label={`Ringkasan dari ${scored.length} butir`}>
                    {(Object.keys(STATUS) as (keyof typeof STATUS)[]).map((k) => (
                      <li key={k} className={`${STATUS[k].chip} num rounded-lg! px-3! py-2! text-sm whitespace-normal`}>
                        <span className={`ms sm${STATUS[k].fill ? " fill" : ""}`} aria-hidden="true">{STATUS[k].icon}</span>
                        {STATUS[k].label} {count(k)}
                      </li>
                    ))}
                  </ul>
                  <p className="sunk border rule px-3 py-2 text-sm muted flex items-center gap-2"><span className="ms sm" aria-hidden="true">help</span>{UNKNOWN_HINT}</p>
                </>
              )}
              {noResults ? (
                <p className="text-sm muted">{noResults}</p>
              ) : (
                <ul className="flex flex-col divide-y divide-[color:var(--line)]">
                  {scored.map((i) => {
                    const key = statusOf(i.id);
                    const s = STATUS[key];
                    const evidence = resultOf(i.id)?.evidence?.trim();
                    return (
                      <li key={i.id} className="py-3 flex items-start gap-3">
                        <div className="flex-1 min-w-0">
                          <p className="break-words">{i.text}{i.kind === "nice" && <span className="muted"> (nilai tambah)</span>}{i.kind === "flexible" && <span className="muted"> (fleksibel)</span>}</p>
                          {key !== "unknown" && evidence && <p className="text-sm mt-1 break-words"><span className="muted">Kutipan CV: </span><q className="mark">{evidence}</q></p>}
                        </div>
                        <span className={s.chip}><span className={`ms sm${s.fill ? " fill" : ""}`} aria-hidden="true">{s.icon}</span>{s.label}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {interview.length > 0 && (
              <section aria-labelledby="ask" className={panel}>
                <div className="flex items-center justify-between gap-3">
                  <h2 id="ask" className={h2}>Ditanyakan saat wawancara</h2>
                  <AiLabel>Saran AI</AiLabel>
                </div>
                <div className="flex flex-col gap-3">
                  {interview.map((i) => (
                    <div key={i.id} className="sunk border rule p-3 min-w-0">
                      <p className="text-sm muted break-words">{i.text}</p>
                      {i.interview_question && <p className="mt-1 break-words">&ldquo;{i.interview_question}&rdquo;</p>}
                    </div>
                  ))}
                </div>
              </section>
            )}

            {(() => {
              // What the candidate answered (form or chat), kept visible after approval (5 Dec 2026)
              const c = Array.isArray(app.confirmations) ? app.confirmations[0] : app.confirmations;
              if (!c?.responded_at && !decisionNote) return null;
              const pay = c?.salary_min != null ? rupiah(c.salary_min) + (c.salary_max != null ? ` – ${rupiah(c.salary_max)}` : "") : null;
              const rows: [string, string | null | undefined][] = [
                ["Minat", c?.interest === true ? "Berminat" : c?.interest === false ? "Tidak berminat" : null],
                ["Ekspektasi gaji", c?.salary_raw ? `${c.salary_raw}${pay ? ` (${pay})` : ""}` : pay],
                ["Domisili", c?.domicile], ["Bisa mulai", c?.start_date_text],
                ["Waktu wawancara (lama)", (c?.availability ?? []).join(", ") || null], ["Catatan", c?.note],
              ];
              return (
                <section aria-labelledby="answers" className={panel}>
                  <h2 id="answers" className={h2}><span className="ms muted" aria-hidden="true">fact_check</span>Jawaban kandidat</h2>
                  {c?.responded_at && (
                    <dl className="text-sm grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
                      {rows.filter(([, v]) => v).map(([k, v]) => (
                        <div key={k} className="contents"><dt className="muted">{k}</dt><dd className="break-words">{v}</dd></div>
                      ))}
                    </dl>
                  )}
                  {c?.wants_hr && <p className="text-sm text-clay">Kandidat minta bicara dengan HR.</p>}
                  {decisionNote && <p className="text-sm"><span className="font-semibold">Agent HR:</span> {decisionNote}</p>}
                </section>
              );
            })()}

            {/* Open while the candidate is answering the form: that is when HR reads the conversation. */}
            <details className="group card p-5 min-w-0" open={app.stage === "confirming"}>
              <summary className="cursor-pointer rounded min-h-11 sm:min-h-0 flex items-center gap-2 list-none [&::-webkit-details-marker]:hidden focus-visible:outline-2 focus-visible:outline-offset-2">
                <h2 className={h2}><span className="ms muted" aria-hidden="true">forum</span>Percakapan</h2>
                {recent.length > 0 && <span className="chip num">{recent.length}</span>}
                <span className="ms muted ml-auto transition-transform group-open:rotate-180" aria-hidden="true">expand_more</span>
              </summary>
              <div className="flex flex-col gap-3 pt-3">
                {recent.length === 0 ? (
                  <p className="text-sm muted">Belum ada pesan WhatsApp atau email dengan kandidat ini.</p>
                ) : (
                  <>
                    <MessageList messages={recent} name={name} />
                    <Link href={`/applications/${id}/percakapan`} className="btn btn-text self-start" style={{ paddingLeft: 0 }}>
                      Lihat semua percakapan<span className="sr-only"> dengan {name}</span>
                    </Link>
                  </>
                )}
              </div>
            </details>

            <section aria-labelledby="history" className={panel}>
              <h2 id="history" className={h2}><span className="ms muted" aria-hidden="true">history</span>Riwayat</h2>
              <WorkTrail applicationId={id} />
              <details className="text-sm">
                <summary className="cursor-pointer rounded min-h-11 sm:min-h-0 flex items-center gap-2 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2">
                  Perubahan tahap <span className="chip num">{(eventsRes.data ?? []).length}</span>
                </summary>
                <ol className="flex flex-col gap-2 pt-2">
                  {(eventsRes.data ?? []).map((e, n) => (
                    <li key={n} className="flex items-start gap-3">
                      <span className="ms muted" aria-hidden="true">{stageOf(e.to_stage).icon}</span>
                      <span className="flex-1 min-w-0 break-words">{e.to_stage === "rejected" && app.contact_state === "unreachable" ? "Ditolak, tidak bisa dihubungi" : stageOf(e.to_stage).history}<span className="muted"> · {nameOf(e.by_user)}</span></span>
                      <span className="muted num text-right">{formatWhen(e.at)}</span>
                    </li>
                  ))}
                  {(eventsRes.data ?? []).length === 0 && <li className="muted">Belum ada riwayat.</li>}
                </ol>
              </details>
            </section>
          </div>
        </div>
      </main>
    </>
  );
}

// Cache Components needs the per-request session read inside a Suspense boundary.
export default function ApplicationPage(props: PageProps<"/applications/[id]">) {
  return (
    <Suspense>
      <Detail params={props.params} />
    </Suspense>
  );
}
