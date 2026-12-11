import { Suspense } from "react";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { displayName } from "@/lib/screen";
import { formatWhen } from "@/lib/time";
import { loadConversation } from "@/lib/conversation";
import { MessageList } from "@/components/message-list";
import { LiveRefresh } from "@/lib/realtime";
import { ReplyBox } from "./reply-box";

export const metadata = { title: "Percakapan" };

// Every WhatsApp and email message with this candidate, in order, and HR's reply box: HR can take the conversation over
// from the agent (20261209000029).
async function Conversation({ params }: { params: PageProps<"/applications/[id]/percakapan">["params"] }) {
  const { id } = await params;
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  const [appRes, profileRes] = await Promise.all([
    supabase.from("applications").select("id, job_id, screen, cv_filename, candidates(name, email, phone_e164, opted_out_at, conversation, hr_reason), jobs(title)").eq("id", id).maybeSingle(),
    supabase.from("profiles").select("role").eq("id", auth.user.id).single(),
  ]);
  const app = appRes.data;
  if (!app) notFound();
  const phone = app.candidates?.phone_e164 ?? null;
  const email = app.candidates?.email ?? null;
  const msgs = await loadConversation(supabase, phone, email);
  const name = displayName(app.screen, app.candidates?.name, app.cv_filename);
  const lastIn = [...msgs].reverse().find((m) => m.fromCandidate);
  const conversation = (app.candidates?.conversation ?? "agent") as "agent" | "waiting_hr" | "hr";

  return (
    <>
      <LiveRefresh watch={[{ table: "whatsapp_messages" }, { table: "email_messages" }]} />
      <main className="max-w-3xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-4">
        <nav aria-label="Jejak halaman" className="text-sm muted">
          <Link href={`/jobs/${app.job_id}`} className="hover:underline">{app.jobs?.title}</Link> / <Link href={`/applications/${app.id}`} className="hover:underline">{name}</Link> / Percakapan
        </nav>
        <h1 className="text-2xl font-bold tracking-tight break-words">Percakapan dengan {name}</h1>
        <p className="text-sm muted num break-all">
          {[phone ?? "Tidak ada nomor WhatsApp", email ?? "Tidak ada email"].join(" · ")}
          {app.candidates?.opted_out_at && <span className="text-clay"> · Membalas STOP {formatWhen(app.candidates.opted_out_at)}: tidak dihubungi lagi</span>}
        </p>
        {msgs.length === 0 ? (
          <p className="card p-4 muted">Belum ada pesan WhatsApp atau email dengan kandidat ini.</p>
        ) : (
          <MessageList messages={msgs} name={name} />
        )}
        {app.candidates && (
          <ReplyBox
            applicationId={app.id}
            conversation={conversation}
            channels={{ whatsapp: !!phone, email: !!email, web: msgs.some((m) => m.channel === "web" && m.fromCandidate) }}
            initialChannel={lastIn?.channel ?? "whatsapp"}
            canAct={profileRes.data?.role === "hr"}
            optedOut={!!app.candidates.opted_out_at}
            reason={app.candidates.hr_reason}
          />
        )}
      </main>
    </>
  );
}

export default function Page(props: PageProps<"/applications/[id]/percakapan">) {
  return (
    <Suspense>
      <Conversation params={props.params} />
    </Suspense>
  );
}
