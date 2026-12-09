import { Suspense } from "react";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { AiLabel } from "@/components/ai-label";
import { createClient } from "@/lib/supabase/server";
import { displayName, type Screen } from "@/lib/screen";
import { stageOf } from "@/lib/stages";
import { formatWhen } from "@/lib/time";
import type { Checklist } from "../../../jobs/new/checklist-editor";
import { RefreshWhile } from "../../../jobs/[id]/refresh-while";
import { DecisionButtons, RebriefButton } from "./decision";
import { Notes } from "./notes";

export const metadata = { title: "Bahan wawancara" };

type Brief = {
  summary: string;
  gaps: string[];
  questions: { question: string; checks: "cv_claim" | "gap" | "trait"; about: string; cv_quote: string | null; good_answer: string; weak_answer: string }[];
};

const checkLabel = (q: Brief["questions"][number]) =>
  q.checks === "cv_claim" ? "Mengecek klaim di CV" : q.checks === "gap" ? `Mengecek kekurangan: ${q.about}` : `Mengecek ${q.about}`;

const panel = "card p-6 flex flex-col gap-4 min-w-0";
const h2 = "text-xl font-semibold";

async function BriefPage({ params }: { params: PageProps<"/applications/[id]/brief">["params"] }) {
  const { id } = await params;
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");

  const [profileRes, appRes, interviewRes] = await Promise.all([
    supabase.from("profiles").select("role").eq("id", auth.user.id).single(),
    supabase
      .from("applications")
      .select("id, stage, cv_filename, screen, brief, brief_error, candidates(name), jobs(title, checklist)")
      .eq("id", id)
      .maybeSingle(),
    supabase.from("interviews").select("start_at, meeting_url, status, notes").eq("application_id", id).order("created_at", { ascending: false }).limit(1).maybeSingle(),
  ]);
  if (profileRes.error || appRes.error || interviewRes.error) throw new Error("Gagal memuat bahan wawancara ini");
  const app = appRes.data;
  if (!app) notFound();
  const role = profileRes.data.role;
  const isHr = role === "hr";
  const interview = interviewRes.data;

  const name = displayName(app.screen, app.candidates?.name, app.cv_filename);
  const job = app.jobs?.title ?? "Lowongan";
  const brief = app.brief as Brief | null;
  const items = (app.jobs?.checklist as unknown as Checklist | null)?.items ?? [];
  const results = (app.screen as Screen | null)?.results ?? [];
  const met = (kind: "must" | "nice") => {
    const of = items.filter((i) => i.kind === kind);
    return `${of.filter((i) => results.find((r) => r.item_id === i.id)?.status === "met").length} dari ${of.length}`;
  };
  const pending = !brief && !app.brief_error && app.stage === "interview_booked";
  const stage = stageOf(app.stage);
  const deciding = app.stage === "interview_booked";

  return (
    <>
      <RefreshWhile active={pending} />
      <main className="max-w-7xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-0">
            <nav aria-label="Jejak halaman" className="text-sm muted">
              <Link href={`/applications/${app.id}`} className="inline-flex items-center min-h-6 hover:underline">{name}</Link> /{" "}
              <span className="font-semibold text-[color:var(--ink)]" aria-current="page">Bahan wawancara</span>
            </nav>
            <h1 className="mt-2 text-2xl font-bold tracking-tight break-words">Bahan wawancara: {name}, {job}</h1>
            {interview && (
              <p className="mt-2 text-sm muted flex flex-wrap items-center gap-x-4 gap-y-1">
                <span className="flex items-center gap-1"><span className="ms sm" aria-hidden="true">event</span>{formatWhen(interview.start_at)}</span>
                {interview.status === "booked" && <span className="chip chip-teal"><span className="ms sm" aria-hidden="true">event_available</span>Wawancara terjadwal</span>}
              </p>
            )}
          </div>
          {interview?.status === "booked" && interview.meeting_url?.startsWith("https://") && (
            <a href={interview.meeting_url} target="_blank" rel="noopener noreferrer" className="btn btn-primary">
              <span className="ms" aria-hidden="true">videocam</span>Buka link meeting
            </a>
          )}
        </div>

        <div className="grid grid-cols-[minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_400px] gap-6 items-start">
          <div className="flex flex-col gap-6 min-w-0">
            {pending && (
              <section className={panel}>
                <p className="text-sm muted" role="status">Bahan wawancara sedang disusun. Halaman ini diperbarui otomatis.</p>
              </section>
            )}
            {app.brief_error && (
              <section className={panel}>
                <p role="alert">Bahan wawancara dari AI gagal dibuat.</p>
                {isHr && <RebriefButton applicationId={app.id} />}
              </section>
            )}
            {brief && (
              <>
                <section aria-labelledby="sum" className={panel}>
                  <h2 id="sum" className={h2}>Ringkasan</h2>
                  <p className="text-lg leading-relaxed break-words">{brief.summary}</p>
                  <div className="grid grid-cols-[minmax(0,1fr)] sm:grid-cols-[repeat(2,minmax(0,1fr))] gap-3">
                    <div className="sunk border rule p-4 flex flex-col gap-2 min-w-0">
                      <p className="flex items-center gap-2 text-lg font-semibold"><span className="ms muted" aria-hidden="true">checklist</span>Checklist</p>
                      <p className="num flex items-center gap-2"><span className="ms sm text-teal" aria-hidden="true">check_circle</span>{met("must")} syarat wajib terpenuhi</p>
                      <p className="num flex items-center gap-2"><span className="ms sm text-teal" aria-hidden="true">check_circle</span>{met("nice")} nilai tambah</p>
                    </div>
                    <div className={`border p-4 rounded-lg flex flex-col gap-2 min-w-0 ${brief.gaps.length ? "bg-clay-tint" : "sunk rule"}`} style={brief.gaps.length ? { borderColor: "var(--clay)" } : undefined}>
                      <p className="flex items-center gap-2 text-lg font-semibold text-clay"><span className="ms" aria-hidden="true">warning</span>Kekurangan</p>
                      {brief.gaps.length ? (
                        <ul className="flex flex-col gap-1">
                          {brief.gaps.map((g, n) => <li key={n} className="break-words">{g}</li>)}
                        </ul>
                      ) : (
                        <p className="text-sm muted">Tidak ada kekurangan yang ditemukan.</p>
                      )}
                    </div>
                  </div>
                </section>

                <section aria-labelledby="qs" className={`${panel} gap-5`}>
                  <div className="flex items-center justify-between gap-3">
                    <h2 id="qs" className={h2}>Pertanyaan untuk ditanyakan</h2>
                    <AiLabel>Saran AI</AiLabel>
                  </div>
                  <ol className="flex flex-col gap-5">
                    {brief.questions.map((q, n) => (
                      <li key={n} className={`flex flex-col gap-3 min-w-0${n > 0 ? " border-t rule pt-5" : ""}`}>
                        <p className={`chip${q.checks === "gap" ? " chip-clay" : ""} self-start max-w-full whitespace-normal break-words`}>{checkLabel(q)}</p>
                        <p className="text-lg font-semibold leading-relaxed break-words"><span className="num">{n + 1}.</span> {q.question}</p>
                        {q.cv_quote && (
                          <div className="border-l-[3px] pl-3 flex flex-col gap-1" style={{ borderColor: "var(--teal)" }}>
                            <p className="text-sm muted">Kutipan dari CV kandidat:</p>
                            <p className="break-words"><q className="mark">{q.cv_quote}</q></p>
                          </div>
                        )}
                        <details className="group border rule rounded-lg overflow-hidden">
                          <summary className="sunk rounded-none! px-4 py-3 min-h-11 flex items-center justify-between gap-2 font-semibold list-none [&::-webkit-details-marker]:hidden focus-visible:outline-2 focus-visible:-outline-offset-2">
                            <span className="flex items-center gap-2"><span className="ms muted" aria-hidden="true">menu_book</span>Panduan jawaban</span>
                            <span className="ms muted transition-transform group-open:rotate-180" aria-hidden="true">expand_more</span>
                          </summary>
                          <div className="p-4 grid grid-cols-[minmax(0,1fr)] sm:grid-cols-[repeat(2,minmax(0,1fr))] gap-3">
                            <div className="bg-teal-tint p-3 rounded-lg min-w-0"><p className="flex items-center gap-1 text-sm font-semibold text-teal"><span className="ms sm" aria-hidden="true">thumb_up</span>Jawaban kuat</p><p className="mt-1 break-words">{q.good_answer}</p></div>
                            <div className="bg-clay-tint p-3 rounded-lg min-w-0"><p className="flex items-center gap-1 text-sm font-semibold text-clay"><span className="ms sm" aria-hidden="true">thumb_down</span>Jawaban lemah</p><p className="mt-1 break-words">{q.weak_answer}</p></div>
                          </div>
                        </details>
                      </li>
                    ))}
                  </ol>
                </section>
              </>
            )}
          </div>

          <aside className="flex flex-col gap-4 min-w-0 lg:sticky lg:top-6">
            {interview && <Notes applicationId={app.id} initial={interview.notes ?? ""} canEdit={isHr} />}

            <section aria-labelledby="decide" className="card p-6 flex flex-col gap-3">
              {deciding && interview?.status === "cancelled" ? (
                <>
                  <p className="text-sm">Kandidat membatalkan jadwal. Kirim ulang undangan dari papan, atau putuskan sekarang.</p>
                  {isHr && <DecisionButtons applicationId={app.id} name={name} />}
                </>
              ) : deciding && isHr ? (
                <>
                  <h2 id="decide" className={h2}>Keputusan Anda</h2>
                  <p className="text-sm muted -mt-1">Pilih hasil setelah wawancara selesai.</p>
                  <DecisionButtons applicationId={app.id} name={name} />
                </>
              ) : deciding ? (
                <p className="text-sm">Menunggu keputusan HR.</p>
              ) : (
                <span className={`chip self-start${app.stage === "offer" ? " chip-teal" : ""}`}>
                  <span className="ms sm" aria-hidden="true">{stage.icon}</span>{stage.label}
                </span>
              )}
            </section>
          </aside>
        </div>
      </main>
    </>
  );
}

// Cache Components needs the per-request session read inside a Suspense boundary.
export default function Page(props: PageProps<"/applications/[id]/brief">) {
  return (
    <Suspense>
      <BriefPage params={props.params} />
    </Suspense>
  );
}
