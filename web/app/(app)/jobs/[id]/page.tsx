import Link from "next/link";
import { Suspense } from "react";
import { notFound, redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { displayName, type Screen } from "@/lib/screen";
import { HELD, partScore } from "@/lib/assessment";
import type { Checklist } from "../new/checklist-editor";
import { formatWhen, agoInline, nowMs } from "@/lib/time";
import { CandidateCard, type CardData } from "./candidate-card";
import { InterviewCard, type InterviewCardData } from "./interview-card";
import { ConfirmCard, type ConfirmCardData } from "./confirm-card";
import { RefreshWhile } from "./refresh-while";
import { LiveRefresh } from "@/lib/realtime";
import { ScreeningNote } from "./screening-note";
import { ToNotifySheet, type Pending } from "./to-notify-sheet";
import { UploadZone } from "./upload-zone";
import { SlotsPanel } from "./slots-panel";
import { DEMO_STOP_AT_INTERVIEW } from "@/lib/demo";
import { salaryRange } from "@/lib/money";
import { fitMissed } from "@/lib/fit";
import { stageOf } from "@/lib/stages";
import { FitBulk } from "./fit-bulk";
import { JobAiCost } from "./job-ai-cost";
import { SettingsSheet } from "./settings-sheet";
import type { Scoring } from "./scoring-dialog";
import { DocTitle } from "./doc-title";
import { PartialLoadNote, logFailed } from "@/lib/partial-load";

// Static on purpose: with cacheComponents, a title read from the database would block the prerendered shell.
// DocTitle swaps in the job title on the client.
export const metadata = { title: "Papan lowongan" };

// Within a lane: overall score (highest first, unscored last), then upload time. The lane itself comes from code (api/app/ai/lane.py).
function reviewOrder(a: CardData, b: CardData) {
  return (b.overall ?? -1) - (a.overall ?? -1) || a.createdAt.localeCompare(b.createdAt) || a.id.localeCompare(b.id);
}

const colHead = "flex items-center gap-2 px-1 text-lg font-semibold";
const colCount = "chip num bg-[var(--card)]! border rule"; // ! because theme.css is unlayered and beats utilities
const colEmpty = "px-1 pb-2 text-sm muted";

// One review lane: a heading and its cards; empty lanes are left out.
const LaneGroup = ({ id, title, count, tone, children }: { id: string; title: string; count: number; tone: string; children: React.ReactNode }) =>
  count === 0 ? null : (
    <div className="flex flex-col gap-3" role="group" aria-labelledby={id}>
      <p id={id} className={`px-1 text-[13px] font-semibold uppercase tracking-wide ${tone}`}>{title} <span className="chip num ml-1 normal-case">{count}</span></p>
      {children}
    </div>
  );

async function Board({ params }: { params: PageProps<"/jobs/[id]">["params"] }) {
  const { id } = await params;
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");

  const [profileRes, jobRes, appsRes] = await Promise.all([
    supabase.from("profiles").select("role").eq("id", auth.user.id).single(),
    supabase.from("jobs").select("id, title, checklist, status, interview_link, salary_min, salary_max, show_salary, location, work_schedule, auto_advance, auto_level, checklist_version, seniority, weights, contact_min_score, contact_min_coverage").eq("id", id).maybeSingle(),
    supabase
      .from("applications")
      .select("id, stage, cv_filename, screen, overall_score, weight_coverage, potential, recommendation, lane, lane_reasons, ai_error, brief_error, contact_state, checklist_version, source, created_at, decision_note, candidates(name, email, phone_e164, opted_out_at)")
      .eq("job_id", id)
      .order("created_at")
      .order("id"),
  ]);
  const job = jobRes.data;
  if (!job) notFound();
  const apps = appsRes.data ?? [];
  const isCeo = profileRes.data?.role === "ceo";
  if (job.status === "draft") redirect(isCeo ? "/" : `/jobs/new?id=${job.id}`);

  const must = ((job.checklist as unknown as Checklist | null)?.items ?? []).filter((i) => i.kind === "must");
  const mustText = new Map(must.map((m) => [m.id, m.text]));

  // Interview, decision and offer cards need the latest interview, the one reminder and the stage events.
  const later = apps.filter((a) => ["shortlisted", "interview_invited", "interview_booked", "offer"].includes(a.stage)).map((a) => a.id);
  // the interview cards also show "Bisa mulai" from the candidate's answers
  const confirmingIds = apps.filter((a) => ["confirming", "shortlisted", "interview_invited", "interview_booked", "offer"].includes(a.stage)).map((a) => a.id);
  const phones = apps.filter((a) => a.stage === "confirming" && a.candidates?.phone_e164).map((a) => a.candidates!.phone_e164!);
  const emails = apps.filter((a) => a.stage === "confirming" && a.candidates?.email).map((a) => a.candidates!.email!.toLowerCase());
  const [interviewsRes, remindersRes, eventsRes, confirmRes, waRes, mailRes] = await Promise.all([
    supabase.from("interviews").select("application_id, status, start_at, end_at, meeting_url").in("application_id", later).order("created_at", { ascending: false }),
    supabase.from("reminders").select("application_id, sent_at").eq("stage", "interview_invited").in("application_id", later),
    supabase.from("stage_events").select("application_id, to_stage, at").in("to_stage", ["interview_invited", "offer", "shortlisted"]).in("application_id", later).order("at", { ascending: false }),
    supabase
      .from("confirmations")
      .select("application_id, sent_at, send_after, responded_at, interest, salary_min, salary_max, salary_kind, wants_hr, domicile, start_date_text, availability, note, conflicts")
      .in("application_id", confirmingIds),
    // The latest WhatsApp message per candidate number, for the card's conversation line
    supabase.from("whatsapp_messages").select("phone_e164, direction, body, at").in("phone_e164", phones).order("at", { ascending: false }).limit(200),
    supabase.from("email_messages").select("address, direction, body, at").in("address", emails).eq("verified", true).order("at", { ascending: false }).limit(200),
  ]);
  const partial = logFailed("job board", { appsRes, interviewsRes, remindersRes, eventsRes, confirmRes, waRes, mailRes });
  const latest = new Map<string, NonNullable<typeof interviewsRes.data>[number]>();
  for (const i of (interviewsRes.data ?? [])) if (!latest.has(i.application_id)) latest.set(i.application_id, i);
  const reminded = new Map((remindersRes.data ?? []).map((r) => [r.application_id, r.sent_at]));
  const entered = new Map<string, string>();
  for (const e of (eventsRes.data ?? [])) if (!entered.has(`${e.application_id}:${e.to_stage}`)) entered.set(`${e.application_id}:${e.to_stage}`, e.at);
  const now = nowMs();

  const rows = apps.filter((a) => a.stage === "screening" || a.stage === "needs_review").map((a) => {
    const results = ((a.screen as Screen | null)?.results ?? []);
    const met = new Set(results.filter((r) => r.status === "met").map((r) => r.item_id));
    const quoted = results.filter((r) => r.evidence?.trim());
    const quote = (quoted.find((r) => r.status === "met") ?? quoted[0])?.evidence?.trim() ?? null;
    const mustMet = must.filter((m) => met.has(m.id));
    const status = (itemId: string) => results.find((r) => r.item_id === itemId)?.status;
    const card: CardData = {
      id: a.id,
      stage: a.stage as CardData["stage"],
      name: displayName(a.screen, a.candidates?.name, a.cv_filename),
      email: a.candidates?.email ?? null,
      phone: a.candidates?.phone_e164 ?? null,
      aiError: a.ai_error as CardData["aiError"],
      recommendation: a.recommendation as CardData["recommendation"],
      lane: (a.lane as CardData["lane"]) ?? "perlu_dicek", // not backfilled yet: someone should look
      outdated: a.checklist_version !== null && a.checklist_version < job.checklist_version,
      origin: ["portal", "karir", "whatsapp", "email"].includes(a.source) ? (a.source as CardData["origin"]) : null,
      competency: partScore((a.screen as Screen | null)?.evaluation, "competency"),
      experience: partScore((a.screen as Screen | null)?.evaluation, "experience"),
      overall: a.overall_score,
      coverage: a.weight_coverage,
      potential: a.potential as CardData["potential"],
      assessed: !!(a.screen as Screen | null)?.evaluation,
      held: a.decision_note?.startsWith(HELD) ? a.decision_note.slice(HELD.length) : null,
      mustMet: mustMet.length,
      mustTotal: must.length,
      missing: must.filter((m) => status(m.id) === "not_met").map((m) => m.text),
      unknown: must.filter((m) => !met.has(m.id) && status(m.id) !== "not_met").map((m) => m.text),
      quote,
      filename: a.cv_filename,
      createdAt: a.created_at ?? "",
    };
    const reason = ((a.lane_reasons as string[] | null) ?? [])[0];
    return { card, reason: reason ? (mustText.get(reason) ?? reason) : null };
  });

  const inLane = (l: CardData["lane"]) => rows.filter((r) => r.card.stage === "needs_review" && r.card.lane === l);
  const stillScreening = rows.filter((r) => r.card.stage === "screening").map((r) => r.card).sort(reviewOrder);
  const strong = inLane("rekomendasi_kuat").map((r) => r.card).sort(reviewOrder);
  const check = inLane("perlu_dicek").map((r) => r.card).sort(reviewOrder);
  const failing = inLane("belum_memenuhi").sort((a, b) => reviewOrder(a.card, b.card));
  const reasonCounts = new Map<string, number>();
  for (const r of failing) if (r.reason) reasonCounts.set(r.reason, (reasonCounts.get(r.reason) ?? 0) + 1);
  const reviewCount = rows.length;

  const finished = apps
    .filter((a) => FINISHED.includes(a.stage))
    .map((a) => ({ id: a.id, name: displayName(a.screen, a.candidates?.name, a.cv_filename), label: stageOf(a.stage).label }));

  const answers = new Map((confirmRes.data ?? []).map((c) => [c.application_id, c]));
  const lastWa = new Map<string, { direction: string; body: string; at: string }>();
  for (const m of (waRes.data ?? [])) if (!lastWa.has(m.phone_e164)) lastWa.set(m.phone_e164, m);
  const lastMail = new Map<string, { direction: string; body: string; at: string }>();
  for (const m of (mailRes.data ?? [])) if (!lastMail.has(m.address)) lastMail.set(m.address, m);
  const confirming: ConfirmCardData[] = apps
    .filter((a) => a.stage === "confirming")
    .map((a) => {
      const c = answers.get(a.id);
      const answeredNow = c?.responded_at ? agoInline(c.responded_at) : null;
      return {
        id: a.id,
        name: displayName(a.screen, a.candidates?.name, a.cv_filename),
        contactState: a.contact_state as ConfirmCardData["contactState"],
        sentAgo: c?.sent_at ? agoInline(c.sent_at) : null,
        queued: !c?.sent_at && !!c?.send_after,
        answeredAgo: answeredNow,
        since: c?.responded_at ?? c?.sent_at ?? "",
        lastMessage: (() => {
          // the newer of the latest WhatsApp and the latest email
          const wa = a.candidates?.phone_e164 ? lastWa.get(a.candidates.phone_e164) : undefined;
          const em = a.candidates?.email ? lastMail.get(a.candidates.email.toLowerCase()) : undefined;
          const [m, channel] = wa && (!em || wa.at >= em.at) ? [wa, "whatsapp" as const] : em ? [em, "email" as const] : [undefined, "whatsapp" as const];
          return m ? { channel, fromCandidate: m.direction === "in", text: m.body, ago: agoInline(m.at) } : null;
        })(),
        interest: c?.interest ?? null,
        salaryMin: c?.salary_min ?? null,
        salaryMax: c?.salary_max ?? null,
        domicile: c?.domicile ?? null,
        startDate: c?.start_date_text ?? null,
        availability: c?.availability ?? [],
        note: c?.note ?? null,
        conflicts: (c?.conflicts as string[] | null) ?? [],
        jobSalaryMin: job.salary_min,
        jobSalaryMax: job.salary_max,
        missed: fitMissed({
          lane: a.lane, interest: c?.interest ?? null, salaryMin: c?.salary_min ?? null, salaryKind: c?.salary_kind ?? null,
          conflicts: (c?.conflicts as string[] | null) ?? [], wantsHr: !!c?.wants_hr,
          jobSalaryMax: job.salary_max, jobLocation: job.location, jobLink: job.interview_link,
        }),
        decisionNote: a.decision_note ?? null,
      };
    })
    // answered first (they wait for HR), then the longest waiting
    .sort((x, y) => Number(y.answeredAgo !== null) - Number(x.answeredAgo !== null) || x.since.localeCompare(y.since) || x.id.localeCompare(y.id));
  const interview: InterviewCardData[] = [];
  const decision: InterviewCardData[] = [];
  const offer: InterviewCardData[] = [];
  for (const a of apps) {
    const iv = latest.get(a.id);
    const sentAt = entered.get(`${a.id}:interview_invited`);
    const yesAt = entered.get(`${a.id}:offer`);
    const done = a.stage === "interview_booked" && iv?.status === "booked" && new Date(iv.start_at).getTime() <= now;
    const kind: InterviewCardData["kind"] | null =
      a.stage === "shortlisted" ? "shortlisted"
      : a.stage === "interview_invited" ? "invited"
      : a.stage === "interview_booked" ? (done && !DEMO_STOP_AT_INTERVIEW ? "decision" : iv?.status === "booked" ? "booked" : iv ? "cancelled" : "invited")
      : a.stage === "offer" ? "offer"
      : null;
    if (!kind) continue;
    const reminder = reminded.get(a.id);
    const card: InterviewCardData = {
      id: a.id,
      kind,
      name: displayName(a.screen, a.candidates?.name, a.cv_filename),
      email: a.candidates?.email ?? null,
      sentAgo: sentAt ? agoInline(sentAt) : null,
      reminderOn: reminder ? formatWhen(reminder) : null,
      startLabel: iv ? formatWhen(iv.start_at).replace(/ WIB$/, "") : null, // cards show "14.30" without WIB
      meetingUrl: iv?.meeting_url ?? null,
      doneAgo: done && iv ? agoInline(iv.end_at ?? iv.start_at) : null,
      briefFailed: !!a.brief_error,
      yesAgo: yesAt ? agoInline(yesAt) : null,
      readyAgo: entered.get(`${a.id}:shortlisted`) ? agoInline(entered.get(`${a.id}:shortlisted`)!) : null,
      startDate: answers.get(a.id)?.start_date_text ?? null,
    };
    // In the demo an offer made before the flag stays visible in the Interview column, with its Reject.
    (kind === "offer" && !DEMO_STOP_AT_INTERVIEW ? offer : kind === "decision" ? decision : interview).push(card);
  }
  const pending: Pending[] = apps
    .filter((a) => a.stage === "rejected_pending")
    .map((a) => ({ id: a.id, name: displayName(a.screen, a.candidates?.name, a.cv_filename), email: a.candidates?.email ?? null, phone: a.candidates?.phone_e164 ?? null, optedOut: Boolean(a.candidates?.opted_out_at) }));
  const screening = stillScreening.length;
  const canAct = !isCeo;
  const empty = apps.length === 0;
  const salary = salaryRange(job.salary_min, job.salary_max);
  const link = job.interview_link?.replace(/^https?:\/\//i, "").replace(/\/$/, "");
  const open = job.status === "open";

  return (
    <>
      <LiveRefresh watch={[
        { table: "applications", filter: `job_id=eq.${job.id}` }, { table: "jobs", filter: `id=eq.${job.id}` },
        { table: "confirmations" }, { table: "interviews" }, { table: "whatsapp_messages" }, { table: "email_messages" },
      ]} />
      <DocTitle title={job.title} />
      <RefreshWhile active={screening > 0} />
      <main className="max-w-[100rem] mx-auto w-full px-4 sm:px-6 py-8">
        {partial && <div className="mb-4"><PartialLoadNote /></div>}
        <section className="flex flex-wrap items-start justify-between gap-4 border-b rule pb-6">
          <div className="min-w-0 flex-1 basis-80">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <h1 className="text-2xl font-bold tracking-tight break-words min-w-0">{job.title}</h1>
              {open ? <span className="chip chip-teal">Lowongan aktif</span> : <span className="chip">Ditutup</span>}
            </div>
            <div className="mt-1 text-[15px] muted num flex flex-wrap items-center gap-x-3 gap-y-1">
              <JobChecklist checklist={job.checklist as unknown as Checklist | null} version={job.checklist_version} />
              <span>{apps.length} CV</span>
              {screening > 0 && (
                <span className="flex items-center gap-1" role="status">
                  <span className="ms sm" aria-hidden="true">hourglass_top</span>{screening} sedang dinilai
                </span>
              )}
            </div>
            <p className="mt-1 text-[15px] muted num flex flex-wrap items-center gap-x-3 gap-y-1">
              {salary && (
                <span className="flex items-center gap-1">
                  {salary}
                  {!job.show_salary && (
                    <span className="ms sm" role="img" aria-label="tidak ditampilkan ke kandidat" title="Gaji tidak ditampilkan ke kandidat">visibility_off</span>
                  )}
                </span>
              )}
              {job.location && <span className="break-words">{job.location}</span>}
              <span className={`flex items-center gap-0.5 ${link ? "text-teal" : "text-clay"}`} title={link ?? "Tambahkan di Atur lowongan"}>
                <span className="ms sm" aria-hidden="true">{link ? "check" : "close"}</span>
                {link ? "Link jadwal wawancara siap" : "Belum ada link jadwal wawancara"}
              </span>
              <JobAiCost jobId={job.id} compact />
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-end gap-2 max-w-full sm:max-w-md">
            {canAct && open && !empty && <UploadZone jobId={job.id} title={job.title} empty={false} />}
            <SettingsSheet
              job={{ ...job, auto_level: job.auto_level === "longgar" ? "longgar" : "ketat", seniority: job.seniority as Scoring["seniority"], weights: job.weights as Scoring["weights"] }}
              canAct={canAct}
              inProgress={apps.filter((a) => !FINISHED.includes(a.stage)).length}
            />
            <ToNotifySheet jobId={job.id} items={pending} canAct={canAct} />
          </div>
        </section>

        <ScreeningNote jobId={job.id} />

        {open && (
          <SlotsPanel jobId={job.id} canAct={canAct} waiting={apps.filter((a) => a.stage === "shortlisted").length} />
        )}

        {canAct && open && empty && <UploadZone jobId={job.id} title={job.title} empty />}

        {/* Columns fit the space the page actually has (sidebar and docked chat take part of the screen): each at least 18rem, so cards never overflow. */}
        <div className="mt-6 grid grid-cols-[repeat(auto-fit,minmax(min(18rem,100%),1fr))] gap-4 items-start">
          <section className="sunk border rule p-4 flex flex-col gap-3 min-w-0" aria-labelledby="col-review">
            <h2 id="col-review" className={colHead}>
              Perlu ditinjau
              <span className={colCount}>{reviewCount}</span>
            </h2>
            {reviewCount === 0 && <p className={colEmpty}>Belum ada. CV yang sudah dinilai muncul di sini.</p>}
            {stillScreening.map((c) => <CandidateCard key={c.id} card={c} canAct={canAct} />)}
            <LaneGroup id="lane-strong" title="Rekomendasi kuat" count={strong.length} tone="text-teal">
              {strong.map((c) => <CandidateCard key={c.id} card={c} canAct={canAct} />)}
            </LaneGroup>
            <LaneGroup id="lane-check" title="Perlu dicek" count={check.length} tone="muted">
              {check.map((c) => <CandidateCard key={c.id} card={c} canAct={canAct} />)}
            </LaneGroup>
            {failing.length > 0 && (
              <details className="flex flex-col gap-3">
                <summary className="cursor-pointer rounded px-1 py-1 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2">
                  Belum memenuhi syarat wajib <span className="chip num ml-1">{failing.length}</span>
                  {[...reasonCounts].map(([reason, n]) => (
                    <span key={reason} className="block mt-1 ml-4 text-sm font-normal muted break-words"><span className="num">{n}</span> · {reason}</span>
                  ))}
                </summary>
                <div className="flex flex-col gap-3">
                  {failing.map((r) => <CandidateCard key={r.card.id} card={r.card} canAct={canAct} />)}
                </div>
              </details>
            )}
          </section>
          <section className="sunk border rule p-4 flex flex-col gap-3 min-w-0" aria-labelledby="col-confirm">
            <h2 id="col-confirm" className={colHead}>
              Konfirmasi kandidat
              <span className={colCount}>{confirming.length}</span>
            </h2>
            {canAct && <FitBulk items={confirming.filter((c) => c.answeredAgo !== null && c.missed.length === 0).map((c) => ({ id: c.id, name: c.name }))} />}
            {confirming.length === 0 && <p className={colEmpty}>Belum ada. Pilih &ldquo;Kirim form konfirmasi&rdquo; di kolom Perlu ditinjau.</p>}
            {confirming.map((c) => <ConfirmCard key={c.id} card={c} canAct={canAct} />)}
          </section>
          <section className="sunk border rule p-4 flex flex-col gap-3 min-w-0" aria-labelledby="col-interview">
            <h2 id="col-interview" className={colHead}>
              Wawancara
              <span className={colCount}>{interview.length}</span>
            </h2>
            {interview.length === 0 && <p className={colEmpty}>Belum ada. Kandidat siap wawancara muncul di sini.</p>}
            {interview.map((c) => <InterviewCard key={`${c.id}:${c.kind}`} card={c} canAct={canAct} />)}
          </section>
          {!DEMO_STOP_AT_INTERVIEW && (
            <>
          <section className="sunk border rule p-4 flex flex-col gap-3 min-w-0" aria-labelledby="col-decision">
            <h2 id="col-decision" className={colHead}>
              Keputusan
              <span className={colCount}>{decision.length}</span>
            </h2>
            {decision.length === 0 && <p className={colEmpty}>Belum ada. Kandidat yang sudah selesai wawancara menunggu keputusan Anda di sini.</p>}
            {decision.map((c) => <InterviewCard key={`${c.id}:${c.kind}`} card={c} canAct={canAct} />)}
          </section>
          <section className="sunk border rule p-4 flex flex-col gap-3 min-w-0" aria-labelledby="col-offer">
            <h2 id="col-offer" className={colHead}>
              Penawaran
              <span className={colCount}>{offer.length}</span>
            </h2>
            {offer.length === 0 && <p className={colEmpty}>Belum ada. Kandidat yang ditandai untuk penawaran muncul di sini.</p>}
            {offer.map((c) => <InterviewCard key={`${c.id}:${c.kind}`} card={c} canAct={canAct} />)}
          </section>
            </>
          )}
        </div>
        {finished.length > 0 && (
          <details className="group mt-8 border-t rule pt-4">
            <summary className="cursor-pointer list-none rounded px-1 py-1 text-lg font-semibold focus-visible:outline-2 focus-visible:outline-offset-2">
              <span className="ms muted align-middle transition-transform group-open:rotate-90" aria-hidden="true">chevron_right</span>
              Selesai <span className="chip num ml-1">{finished.length}</span>
              <span className="block mt-1 ml-4 text-sm font-normal muted">Kandidat yang prosesnya sudah berakhir: ditolak, mundur, atau masuk penawaran.</span>
            </summary>
            <ul className="mt-2 flex flex-col divide-y divide-[var(--line)]">
              {finished.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1 py-2">
                  <Link href={`/applications/${a.id}`} className="font-medium underline-offset-2 hover:underline break-words min-w-0">{a.name}</Link>
                  <span className="chip text-xs">{a.label}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </main>
    </>
  );
}

// Cache Components needs the per-request session read inside a Suspense boundary.
// Same list as the API (db.FINISHED_STAGES): nothing left for HR or the candidate to do.
const FINISHED = ["rejected", "withdrawn", "hired", "offer"];

export default function JobBoardPage(props: PageProps<"/jobs/[id]">) {
  return (
    <Suspense>
      <Board params={props.params} />
    </Suspense>
  );
}

const GROUPS: { kind: Checklist["items"][number]["kind"]; title: string; icon: string }[] = [
  { kind: "must", title: "Syarat wajib", icon: "verified" },
  { kind: "nice", title: "Nilai tambah", icon: "add_circle" },
  { kind: "flexible", title: "Fleksibel", icon: "swap_horiz" },
  { kind: "experience", title: "Pengalaman serupa", icon: "work_history" },
  { kind: "interview", title: "Ditanyakan saat wawancara", icon: "record_voice_over" },
];

// The locked checklist every CV on this board is scored against. Read-only: changing it means a new job.
function JobChecklist({ checklist, version }: { checklist: Checklist | null; version: number }) {
  const items = checklist?.items ?? [];
  if (items.length === 0) return null;
  return (
    // Open, it takes the whole row so the list sits under the summary; the counts wrap below it.
    <details className="open:basis-full">
      <summary className="cursor-pointer rounded inline-flex items-center gap-1 min-h-11 sm:min-h-0 font-semibold text-teal focus-visible:outline-2 focus-visible:outline-offset-2" title="Checklist terkunci">
        Checklist v{version}<span className="ms sm" aria-hidden="true">arrow_right</span><span className="num">{items.length} butir</span>
      </summary>
      <div className="mt-2 mb-2 card px-4 py-3 grid gap-4 md:grid-cols-2 text-[color:var(--ink)]">
        {GROUPS.map((g) => {
          const list = items.filter((i) => i.kind === g.kind);
          if (list.length === 0) return null;
          return (
            <section key={g.kind} aria-label={g.title} className="flex flex-col gap-1.5 min-w-0">
              <h3 className="text-sm font-semibold flex items-center gap-1.5">
                <span className="ms sm muted" aria-hidden="true">{g.icon}</span>{g.title} <span className="muted num">({list.length})</span>
              </h3>
              <ul className="flex flex-col gap-1 text-sm">
                {list.map((i) => (
                  <li key={i.id} className="sunk rounded-md px-2.5 py-1.5 break-words">
                    {i.text}
                    {i.min_years !== null && <span className="muted num"> · minimal {i.min_years} tahun</span>}
                    {i.interview_question && <span className="block text-xs muted mt-0.5">Pertanyaan: {i.interview_question}</span>}
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
    </details>
  );
}
