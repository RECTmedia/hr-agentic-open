import { Suspense } from "react";
import Link from "next/link";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { agoInline, nowMs } from "@/lib/time";
import { displayName } from "@/lib/screen";
import { ActionList, MorningSummary, type Decision } from "../morning-summary";
import { TodayLog } from "../today-log";
import { AgentTeam } from "@/components/agent-team";
import { UnmatchedInbox } from "../unmatched-inbox";
import { ChannelAlert } from "../channel-alert";
import { LiveRefresh } from "@/lib/realtime";
import { fitMissed } from "@/lib/fit";
import { PartialLoadNote, logFailed } from "@/lib/partial-load";

const DAY = 86_400_000;
const WIB = 7 * 3_600_000; // Asia/Jakarta is UTC+7 all year (no DST)
const hhmm = (iso: string) =>
  new Intl.DateTimeFormat("id-ID", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Jakarta" }).format(new Date(iso)).replace(":", ".");
const tanggal = (ms: number) =>
  new Intl.DateTimeFormat("id-ID", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Jakarta" }).format(new Date(ms));



type Open = {
  id: string;
  job_id: string;
  stage: string;
  lane: string | null;
  contact_state: string | null;
  updated_at: string | null;
  screen: unknown;
  cv_filename: string;
  candidates: { name: string | null } | null;
  jobs: { title: string; status: string; salary_max: number | null; location: string | null; interview_link: string | null } | null;
  confirmations: { sent_at: string | null; send_after: string | null; responded_at: string | null; interest: boolean | null;
    salary_min: number | null; salary_kind: string | null; conflicts: unknown; wants_hr: boolean | null }[] | { sent_at: string | null; send_after: string | null; responded_at: string | null; interest: boolean | null;
    salary_min: number | null; salary_kind: string | null; conflicts: unknown; wants_hr: boolean | null } | null;
};
type Waiting = { key: string; who: string; what: string; job: string; since: string; at: string };

const CONTACT_PROBLEM: Record<string, string> = {
  no_response: "tidak membalas", wants_hr: "minta bicara dengan HR", unreachable: "tidak bisa dihubungi",
};

// "Perlu tindakan" (one card per job and kind of decision, most urgent first) and "Sedang menunggu"
// (who is waited on, and since when). Every number is counted here from the database rows.
function workList(rows: Open[], jobs: { id: string; title: string; status: string; created_at: string | null }[], jobsWithSlots: Set<string>) {
  const groups = new Map<string, { order: number; title: string; action: string; jobId: string; job: string; items: Open[]; oldest: string }>();
  const waiting: Waiting[] = [];
  const add = (order: number, kind: string, title: (n: number) => string, action: string, r: Open, at: string | null) => {
    const key = `${kind}:${r.job_id}`;
    const g = groups.get(key) ?? { order, title: "", action, jobId: r.job_id, job: r.jobs?.title ?? "", items: [], oldest: at ?? "" };
    g.items.push(r);
    if (at && (!g.oldest || at < g.oldest)) g.oldest = at;
    g.title = title(g.items.length);
    groups.set(key, g);
  };
  for (const r of rows) {
    const c = Array.isArray(r.confirmations) ? r.confirmations[0] : r.confirmations;
    const name = displayName(r.screen, r.candidates?.name, r.cv_filename);
    if (r.stage === "confirming" && r.contact_state && CONTACT_PROBLEM[r.contact_state]) {
      // before "answered": a candidate who asked for HR also answered, and needs a person, not an approval
      add(5, `contact-${r.contact_state}`, (n) => `${n} ${CONTACT_PROBLEM[r.contact_state!]}`, "Buka kandidat", r, c?.responded_at ?? c?.sent_at ?? r.updated_at);
    } else if (r.stage === "needs_review") {
      if (r.lane === "rekomendasi_kuat") add(2, "strong", (n) => `${n} rekomendasi kuat`, "Kirim form konfirmasi", r, r.updated_at);
      else if (r.lane === "belum_memenuhi") add(4, "reject", (n) => `${n} belum memenuhi syarat`, "Tinjau yang belum memenuhi syarat", r, r.updated_at);
      else add(3, "check", (n) => `${n} perlu dicek`, "Cek kandidat", r, r.updated_at);
    } else if (r.stage === "confirming" && c?.responded_at) {
      const fit = fitMissed({
        lane: r.lane, interest: c.interest, salaryMin: c.salary_min, salaryKind: c.salary_kind,
        conflicts: (c.conflicts as string[] | null) ?? [], wantsHr: !!c.wants_hr,
        jobSalaryMax: r.jobs?.salary_max ?? null, jobLocation: r.jobs?.location ?? null, jobLink: r.jobs?.interview_link ?? null,
      }).length === 0;
      if (fit) add(0, "fit", (n) => `${n} cocok 100%`, "Setujui & kirim undangan", r, c.responded_at);
      else add(1, "ready", (n) => `${n} sudah menjawab`, "Tinjau jawaban", r, c.responded_at);
    } else if (r.stage === "confirming") {
      const what = c?.sent_at ? "menunggu jawaban form konfirmasi" : c?.send_after ? `form konfirmasi dikirim pukul ${hhmm(c.send_after)}` : "form konfirmasi belum terkirim";
      waiting.push({ key: r.id, who: name, what, job: r.jobs?.title ?? "", since: c?.sent_at ? agoInline(c.sent_at) : "", at: c?.sent_at ?? "" });
    } else if (r.stage === "shortlisted") {
      // approved, but the invite waits: the job has no free interview slot (5 Dec 2026)
      if (!jobsWithSlots.has(r.job_id)) add(0, "slots", (n) => `Isi slot wawancara: ${n} kandidat menunggu undangan`, "Isi slot wawancara", r, r.updated_at);
    } else if (r.stage === "interview_invited") {
      // shortcut: updated_at, not the stage_events time the board uses; fine while nothing else touches an invited row
      waiting.push({ key: r.id, who: name, what: "undangan terkirim, belum pilih jadwal", job: r.jobs?.title ?? "", since: r.updated_at ? agoInline(r.updated_at) : "", at: r.updated_at ?? "" });
    }
  }
  for (const j of jobs) {
    if (j.status === "draft") groups.set(`draft:${j.id}`, { order: 6, title: "Checklist belum dikunci", action: "Selesaikan checklist", jobId: j.id, job: j.title, items: [], oldest: j.created_at ?? "" });
  }
  const decisions: Decision[] = [...groups.entries()]
    .sort(([, a], [, b]) => a.order - b.order || a.oldest.localeCompare(b.oldest))
    .map(([key, g]) => ({
      key,
      title: g.title,
      job: g.job,
      since: g.oldest ? agoInline(g.oldest) : null,
      names: g.items.length ? g.items.slice(0, 3).map((r) => displayName(r.screen, r.candidates?.name, r.cv_filename)).join(", ") + (g.items.length > 3 ? `, +${g.items.length - 3}` : "") : null,
      href: key.startsWith("draft:") ? `/jobs/new?id=${g.jobId}` : `/jobs/${g.jobId}`,
      action: g.action,
    }));
  waiting.sort((a, b) => a.at.localeCompare(b.at)); // longest waiting first
  return { decisions, waiting };
}


async function SignedInHome() {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  const { data: profile } = await supabase.from("profiles").select("role").eq("id", auth.user.id).single();
  const isCeo = profile?.role === "ceo";

  const now = nowMs();
  const dayStart = Math.floor((now + WIB) / DAY) * DAY - WIB;

  const [jobsRes, todayRes, openRes, slotsRes, heldRes] = await Promise.all([
    supabase.from("jobs").select("id, title, status, created_at").neq("status", "closed").order("created_at", { ascending: false }),
    supabase
      .from("interviews")
      .select("application_id, start_at, meeting_url, applications(stage, brief, brief_error, screen, cv_filename, jobs(title), candidates(name))")
      .eq("status", "booked")
      .gte("start_at", new Date(dayStart).toISOString())
      .lt("start_at", new Date(dayStart + DAY).toISOString())
      .order("start_at"),
    // Everyone HR or a candidate still has to act on. shortcut: one read of open work; page it if a demo grows past 1000.
    supabase
      .from("applications")
      .select("id, job_id, stage, lane, contact_state, updated_at, screen, cv_filename, candidates(name), jobs!inner(title, status, salary_max, location, interview_link), confirmations(sent_at, send_after, responded_at, interest, salary_min, salary_kind, conflicts, wants_hr)")
      .in("stage", ["needs_review", "confirming", "shortlisted", "interview_invited"])
      .eq("jobs.status", "open"),
    // jobs with at least one free interview slot ahead: without one, approved candidates' invites wait
    supabase.from("interview_slots").select("job_id").is("application_id", null).gt("start_at", new Date(now + 3_600_000).toISOString()),
    // conversations HR took over from the agent (20261209000029)
    supabase.from("candidates").select("id, name, conversation, last_in_at, hr_replied_at, hr_since, applications(id, created_at, jobs(title))").neq("conversation", "agent"),
  ]);
  const partial = logFailed("beranda", { jobsRes, todayRes, openRes, slotsRes, heldRes });
  // Waiting for HR: handed over by the agent, or the candidate wrote again after HR's last reply. Oldest first.
  const forHr = (heldRes.data ?? [])
    .filter((c) => c.conversation === "waiting_hr" || (c.last_in_at && (!c.hr_replied_at || c.last_in_at > c.hr_replied_at)))
    .map((c) => {
      const latest = [...c.applications].sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""))[0];
      return { key: c.id, who: c.name?.trim() || "Kandidat", job: latest?.jobs?.title ?? "", appId: latest?.id, at: c.last_in_at ?? c.hr_since ?? "" };
    })
    .filter((c) => c.appId)
    .sort((a, b) => a.at.localeCompare(b.at));
  const { decisions, waiting } = workList(openRes.data ?? [], jobsRes.data ?? [], new Set((slotsRes.data ?? []).map((s) => s.job_id)));

  // A rejected candidate's interview row stays booked, so only these stages are listed.
  const today = (todayRes.data ?? []).filter((iv) => iv.applications && ["interview_booked", "offer"].includes(iv.applications.stage));

  return (
    <>
      <LiveRefresh watch={[{ table: "applications" }, { table: "confirmations" }, { table: "interviews" }, { table: "interview_slots" }, { table: "jobs" }, { table: "whatsapp_messages" }, { table: "email_messages" }]} />
      <main className="max-w-7xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-8">
        <h1 className="text-2xl font-bold tracking-tight">Beranda · {tanggal(now)}</h1>
        {partial && <PartialLoadNote />}
        <ChannelAlert />

        {today.length > 0 && (
          <section aria-labelledby="today" className="flex flex-col gap-3">
            <h2 id="today" className="flex items-center gap-2 text-xl font-semibold">
              <span className="ms text-teal" aria-hidden="true">event</span>Wawancara hari ini (WIB)
            </h2>
            <ul className="card divide-y rule">
              {today.map((iv) => {
                const app = iv.applications;
                const name = displayName(app?.screen, app?.candidates?.name, app?.cv_filename ?? "");
                return (
                  <li key={iv.application_id + iv.start_at} className="p-4 flex flex-wrap items-center gap-x-4 gap-y-3">
                    <span className="sunk px-3 py-2 font-medium text-lg num">{hhmm(iv.start_at)}</span>
                    <p className="flex-1 min-w-[220px] font-semibold break-words">{name} · {app?.jobs?.title}</p>
                    <Link href={`/applications/${iv.application_id}/brief`}
                      className={`chip chip-lg max-sm:min-h-11 ${app?.brief ? "chip-teal" : ""} hover:underline`}>
                      <span className="ms sm" aria-hidden="true">{app?.brief ? "check_circle" : "schedule"}</span>
                      Bahan wawancara · {app?.brief ? "Siap" : "Belum siap"}
                      <span className="sr-only">, {name}</span>
                    </Link>
                    {iv.meeting_url?.startsWith("https://") && (
                      <a href={iv.meeting_url} target="_blank" rel="noopener noreferrer" className="btn btn-primary">
                        <span className="ms" aria-hidden="true">videocam</span>Buka link meeting
                        <span className="sr-only">, {name} (tab baru)</span>
                      </a>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        {forHr.length > 0 && (
          <section aria-labelledby="for-hr" className="flex flex-col gap-3">
            <h2 id="for-hr" className="flex items-center gap-2 text-xl font-semibold">
              <span className="ms text-clay" aria-hidden="true">support_agent</span>Perlu dibalas HR
              <span className="chip chip-clay num">{forHr.length}</span>
            </h2>
            <ul className="card divide-y rule">
              {forHr.map((c) => (
                <li key={c.key} className="px-4 py-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                  <p className="flex-1 min-w-[220px] break-words">
                    <span className="font-semibold">{c.who}</span><span className="muted"> · {c.job}</span>
                  </p>
                  {c.at && <span className="chip num"><span className="ms sm" aria-hidden="true">schedule</span>{agoInline(c.at)}</span>}
                  <Link href={`/applications/${c.appId}/percakapan`} className="btn btn-text text-[15px]!">
                    {isCeo ? "Lihat percakapan" : "Balas"}<span className="sr-only">: {c.who}</span><span className="ms sm" aria-hidden="true">arrow_forward</span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        )}

        <ActionList decisions={decisions} canAct={!isCeo} />

        <section aria-labelledby="waiting" className="flex flex-col gap-3">
          <h2 id="waiting" className="flex items-center gap-2 text-xl font-semibold">
            <span className="ms muted" aria-hidden="true">hourglass_top</span>Sedang menunggu
            <span className="chip num">{waiting.length}</span>
          </h2>
          {waiting.length === 0 ? (
            <p className="card p-4 muted">Tidak ada kandidat yang sedang ditunggu.</p>
          ) : (
            <ul className="card divide-y rule">
              {waiting.map((w) => (
                <li key={w.key} className="px-4 py-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                  <p className="flex-1 min-w-[220px] break-words">
                    <span className="font-semibold">{w.who}</span><span className="muted"> · {w.what} · {w.job}</span>
                  </p>
                  {w.since && (
                    <span className="chip num"><span className="ms sm" aria-hidden="true">schedule</span>{w.since}</span>
                  )}
                  <Link href={`/applications/${w.key}`} className="btn btn-text text-[15px]!">
                    Buka kandidat<span className="sr-only">: {w.who}</span><span className="ms sm" aria-hidden="true">arrow_forward</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>

        <UnmatchedInbox canAct={!isCeo} />

        <MorningSummary>
          <TodayLog />
          <section aria-labelledby="team" className="flex flex-col gap-3">
            <h3 id="team" className="flex items-center gap-2 font-semibold"><span className="ms text-teal" aria-hidden="true">groups</span>Tim Agent</h3>
            <AgentTeam compact isHr={!isCeo} />
          </section>
        </MorningSummary>
      </main>
    </>
  );
}

// Cache Components needs the per-request session read inside a Suspense boundary.
export const metadata = { title: "Beranda" };

export default function BerandaPage() {
  return (
    <Suspense>
      <SignedInHome />
    </Suspense>
  );
}
