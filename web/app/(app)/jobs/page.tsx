import { Suspense } from "react";
import { LiveRefresh } from "@/lib/realtime";
import Link from "next/link";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { ago, nowMs } from "@/lib/time";
import { DEMO_STOP_AT_INTERVIEW } from "@/lib/demo";
import { Help } from "@/components/help";

export const metadata = { title: "Lowongan" };

const NewJobButton = () => (
  <Link href="/jobs/new" className="btn btn-primary">
    <span className="ms" aria-hidden="true">add</span>Lowongan baru
  </Link>
);

// A count chip: the number first, then the word; "hot" marks the column that waits for HR.
const Count = ({ n, label, icon, hot = false, tone = "", help }: { n: number; label: string; icon: string; hot?: boolean; tone?: string; help?: string }) => (
  <li className={`chip chip-lg ${hot && n > 0 ? "chip-mark" : tone}`}>
    <span className="ms" aria-hidden="true">{icon}</span>
    <strong className="num">{n}</strong> {label}
    {help && <Help text={help} />}
  </li>
);

// Every open or draft job with its pipeline counts.
async function JobsContent() {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  const { data: profile } = await supabase.from("profiles").select("role").eq("id", auth.user.id).single();
  const isCeo = profile?.role === "ceo";
  const now = nowMs();

  const [jobsRes, statsRes] = await Promise.all([
    supabase.from("jobs").select("id, title, status, location, created_at").neq("status", "closed").order("created_at", { ascending: false }),
    // Counted in the database (one row per job): reading every application would stop at 1000 rows.
    supabase.from("job_stats").select("job_id, review, confirming, interview, ceo_decision, offer, last_activity"),
  ]);
  if (jobsRes.error || statsRes.error) throw new Error("Lowongan tidak bisa dimuat");
  const stats = new Map(
    statsRes.data.map((s) => [s.job_id, { review: s.review ?? 0, confirming: s.confirming ?? 0, interview: s.interview ?? 0, decision: s.ceo_decision ?? 0, offer: s.offer ?? 0, last: s.last_activity ?? "" }]),
  );
  const jobs = jobsRes.data.filter((j) => j.status !== "draft");
  const drafts = jobsRes.data.filter((j) => j.status === "draft");

  return (
    <>
      <LiveRefresh watch={[{ table: "jobs" }, { table: "applications" }]} />
      <main className="max-w-7xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="flex items-center gap-3 text-2xl font-bold tracking-tight">
            <span className="icon-tile bg-teal-tint text-teal" aria-hidden="true"><span className="ms">work</span></span>Lowongan aktif
            {jobs.length > 0 && <span className="chip num">{jobs.length}</span>}
          </h1>
          {!isCeo && jobsRes.data.length > 0 && <NewJobButton />}
        </div>

        {jobsRes.data.length === 0 ? (
          <div className="card p-8 flex flex-col items-center gap-4 text-center">
            <p>{isCeo ? "Belum ada lowongan." : "Belum ada lowongan. Buat yang pertama untuk mulai menilai CV."}</p>
            {!isCeo && <NewJobButton />}
          </div>
        ) : jobs.length === 0 ? (
          <p className="card p-4 text-sm muted">Belum ada lowongan aktif. Selesaikan checklist draf di bawah untuk membukanya.</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {jobs.map((j) => {
              const s = stats.get(j.id);
              const last = ago(s?.last || j.created_at || new Date(now).toISOString());
              const interview = (s?.interview ?? 0) + (DEMO_STOP_AT_INTERVIEW ? (s?.decision ?? 0) + (s?.offer ?? 0) : 0);
              return (
                <li key={j.id} className="card p-5 flex flex-wrap items-center gap-x-6 gap-y-3">
                  <div className="min-w-0 flex-1 basis-60">
                    <h2 className="text-lg font-semibold break-words">
                      <Link href={`/jobs/${j.id}`} className="inline-flex items-center min-h-6 hover:underline">{j.title}</Link>
                    </h2>
                    <p className="text-[15px] muted break-words">
                      {j.location && <>{j.location} · </>}Aktivitas terakhir: {last}
                    </p>
                  </div>
                  <ul className="flex flex-wrap items-center gap-2" aria-label={`Jumlah kandidat ${j.title}`}>
                    <Count n={s?.review ?? 0} label="Perlu ditinjau" icon="visibility" hot />
                    <Count n={s?.confirming ?? 0} label="Menunggu form konfirmasi" icon="schedule" help="Form konfirmasi sudah dikirim; menunggu jawaban kandidat atau keputusan Anda." />
                    <Count n={interview} label="Wawancara" icon="event" tone="chip-teal" />
                    {!DEMO_STOP_AT_INTERVIEW && <Count n={s?.decision ?? 0} label="Keputusan" icon="how_to_reg" />}
                    {!DEMO_STOP_AT_INTERVIEW && <Count n={s?.offer ?? 0} label="Penawaran" icon="description" />}
                  </ul>
                  <Link href={`/jobs/${j.id}`} className="btn btn-text sm:ml-auto">
                    <span className="ms" aria-hidden="true">folder_open</span>Buka lowongan<span className="sr-only"> {j.title}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}

        {drafts.length > 0 && (
          <section aria-labelledby="drafts" className="mt-6 border-t rule pt-8 flex flex-col gap-3">
            <h2 id="drafts" className="flex items-center gap-2 text-lg font-bold">
              Draf · Belum dibuka <span className="chip num">{drafts.length}</span>
            </h2>
            <ul className="flex flex-col gap-3">
              {drafts.map((j) => (
                <li key={j.id} className="card p-5 flex flex-wrap items-center gap-x-4 gap-y-2">
                  <h3 className="text-lg font-semibold break-words min-w-0">{j.title}</h3>
                  <span className="chip chip-clay"><span className="ms sm" aria-hidden="true">warning</span>Checklist belum dikunci</span>
                  {isCeo ? (
                    <span className="text-sm muted sm:ml-auto">Menunggu HR menyelesaikan checklist.</span>
                  ) : (
                    <>
                    <p className="muted flex-1 sm:text-center">Selesaikan checklist sebelum lowongan dibuka.</p>
                    <Link href={`/jobs/new?id=${j.id}`} className="btn btn-ghost">
                      <span className="ms sm" aria-hidden="true">checklist</span>Selesaikan checklist<span className="sr-only"> {j.title}</span>
                    </Link>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}
      </main>
    </>
  );
}

// Cache Components needs the per-request session read inside a Suspense boundary.
export default function JobsPage() {
  return (
    <Suspense>
      <JobsContent />
    </Suspense>
  );
}
