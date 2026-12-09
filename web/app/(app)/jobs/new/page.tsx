import { Suspense } from "react";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { JobForm, type Draft } from "./job-form";
import type { Checklist } from "./checklist-editor";

export const metadata = { title: "Lowongan baru" };

async function NewJob({ searchParams }: { searchParams: PageProps<"/jobs/new">["searchParams"] }) {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  const { data: profile } = await supabase.from("profiles").select("role").eq("id", auth.user.id).single();
  // Only HR writes; a CEO has nothing to do here.
  if (profile?.role === "ceo") redirect("/beranda");

  const { id } = await searchParams;
  let draft: Draft | null = null;
  if (typeof id === "string") {
    const { data: job } = await supabase
      .from("jobs")
      .select("id, title, kualifikasi, persona, checklist, status, salary_min, salary_max, show_salary, location, work_schedule")
      .eq("id", id)
      .maybeSingle();
    if (!job) redirect("/jobs");
    if (job.status !== "draft") redirect(`/jobs/${job.id}`);
    draft = { ...job, checklist: job.checklist as unknown as Checklist };
  }

  return (
    <>
      {/* key: a fresh form per job. cacheComponents keeps this page's state across visits, so without it a
          second draft opened from Lowongan showed the first one (and its "Mengunci…") */}
      <JobForm key={draft?.id ?? "new"} draft={draft} />
    </>
  );
}

export default function NewJobPage(props: PageProps<"/jobs/new">) {
  return (
    <Suspense>
      <NewJob searchParams={props.searchParams} />
    </Suspense>
  );
}
