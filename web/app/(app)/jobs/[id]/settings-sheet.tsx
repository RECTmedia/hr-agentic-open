"use client";

import Link from "next/link";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import type { JobDetails } from "@/components/job-details-fields";
import { salaryRange } from "@/lib/money";
import { InterviewLinkDialog } from "./interview-link-dialog";
import { AutoLinkButton } from "./auto-link-button";
import { JobDetailsDialog } from "./job-details-dialog";
import { AutoAdvanceToggle } from "./auto-advance-toggle";
import { JobAiCost } from "./job-ai-cost";
import { CloseJobButton } from "./close-job-button";
import { Help } from "@/components/help";
import { ScoringDialog, type Scoring } from "./scoring-dialog";
import { PARTS, SENIORITY_LABEL, weightsFor } from "@/lib/assessment";

type Props = {
  job: JobDetails & Scoring & { id: string; title: string; status: string; interview_link: string | null; auto_advance: boolean; auto_level: "ketat" | "longgar" };
  canAct: boolean;
  inProgress: number;
};

const heading = "flex flex-wrap items-center gap-1.5 text-lg font-semibold";
const divided = "border-t rule pt-5";

// The job's settings, out of the board header: the same dialogs and toggles that used to sit under the title.
export function SettingsSheet({ job, canAct, inProgress }: Props) {
  const open = job.status === "open";
  const salary = salaryRange(job.salary_min, job.salary_max);
  const details = [salary && `${salary} per bulan${job.show_salary ? "" : " (tidak ditampilkan ke kandidat)"}`, job.location, job.work_schedule].filter(Boolean);
  const link = job.interview_link?.replace(/^https?:\/\//i, "").replace(/\/$/, ""); // host and path only: the https:// prefix is noise

  return (
    <Sheet>
      <SheetTrigger render={<button type="button" className="btn btn-ghost" />}>
        <span className="ms" aria-hidden="true">tune</span>Atur lowongan
      </SheetTrigger>
      <SheetContent side="right" className="data-[side=right]:w-full data-[side=right]:sm:max-w-[480px]">
        <SheetHeader className="p-6 border-b rule">
          <SheetTitle className="text-xl font-bold">Atur lowongan</SheetTitle>
          <SheetDescription className="break-words">{job.title}</SheetDescription>
        </SheetHeader>

        <div className="flex-1 overflow-y-auto px-6 py-5 flex flex-col gap-5 text-[15px]">
          <section aria-labelledby="set-link" className="flex flex-col gap-2">
            <h3 id="set-link" className={heading}>Link jadwal wawancara<Help text="Link Cal.com yang dikirim ke kandidat untuk memilih jadwal wawancara." /></h3>
            {link ? <p className="sunk border rule px-4 py-3 break-all">{link}</p> : <p className="muted">Belum ada link.</p>}
            {canAct && open && (
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <InterviewLinkDialog jobId={job.id} current={job.interview_link} />
                <AutoLinkButton jobId={job.id} replaces={!!job.interview_link} />
              </div>
            )}
          </section>

          <section aria-labelledby="set-details" className={`flex flex-col gap-2 ${divided}`}>
            <h3 id="set-details" className={heading}>Gaji, lokasi, dan jadwal kerja</h3>
            {details.length > 0 ? <p className="break-words num muted">{details.join(" · ")}</p> : <p className="muted">Belum diisi.</p>}
            {canAct && (
              <div>
                <JobDetailsDialog
                  jobId={job.id}
                  current={{ salary_min: job.salary_min, salary_max: job.salary_max, show_salary: job.show_salary, location: job.location, work_schedule: job.work_schedule }}
                />
              </div>
            )}
          </section>

          <section aria-labelledby="set-scoring" className={`flex flex-col gap-2 ${divided}`}>
            <h3 id="set-scoring" className={heading}>Penilaian kandidat<Help text="CV dinilai per bagian. Bobot menentukan skor; skor dan bobot dinilai menentukan kandidat Perlu dicek mana yang dihubungi otomatis." /></h3>
            {job.seniority ? (
              <>
                <p className="muted">Level {SENIORITY_LABEL[job.seniority]}</p>
                <p className="flex flex-wrap gap-1.5 text-sm num">
                  {PARTS.map((p) => <span key={p.key} className="chip">{p.label} {weightsFor(job.seniority, job.weights)[p.key]}%</span>)}
                </p>
                <p className="text-sm muted num">Perlu dicek dihubungi otomatis bila skor ≥ {job.contact_min_score} dan bobot dinilai ≥ {job.contact_min_coverage}%.</p>
              </>
            ) : (
              <p className="muted">Pilih level senioritas. Sampai dipilih, skor tidak dipakai untuk menghubungi otomatis.</p>
            )}
            {canAct && (
              <div>
                <ScoringDialog jobId={job.id} current={{ seniority: job.seniority, weights: job.weights, contact_min_score: job.contact_min_score, contact_min_coverage: job.contact_min_coverage }} />
              </div>
            )}
          </section>

          <section aria-label="Kirim form otomatis" className={`${divided} border-b pb-5`}>
            <AutoAdvanceToggle />
          </section>

          {open && (
            <Link href={`/karir/${job.id}`} target="_blank" rel="noopener noreferrer" className="btn btn-ghost w-full">
              <span className="ms" aria-hidden="true">open_in_new</span>Buka halaman lamaran publik<span className="sr-only"> (dibuka di tab baru)</span>
            </Link>
          )}

          <JobAiCost jobId={job.id} />

          {canAct && open && (
            <section aria-labelledby="set-close" className="rounded-lg border p-5 flex flex-col gap-1 bg-clay-tint" style={{ borderColor: "var(--clay)" }}>
              <h3 id="set-close" className={heading}>Tutup lowongan</h3>
              <CloseJobButton jobId={job.id} title={job.title} inProgress={inProgress} />
            </section>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
