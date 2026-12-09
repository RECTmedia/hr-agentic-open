import { Suspense } from "react";
import { redirect } from "next/navigation";
import { AgentTeam } from "@/components/agent-team";
import { createClient } from "@/lib/supabase/server";

export const metadata = { title: "Tim Agent" };

async function AgentsContent() {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  const { data: profile } = await supabase.from("profiles").select("role").eq("id", auth.user.id).single();
  const isHr = profile?.role !== "ceo";
  return (
    <>
      <main className="max-w-6xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-6">
        <header className="flex flex-col gap-1">
          <h1 className="text-2xl font-bold tracking-tight">Tim Agent</h1>
          <p className="muted">2 agent membantu rekrutmen. Keputusan tetap di tangan HR. Semua jam dalam WIB.</p>
        </header>
        <AgentTeam isHr={isHr} />
      </main>
    </>
  );
}

export default function AgentsPage() {
  return (
    <Suspense>
      <AgentsContent />
    </Suspense>
  );
}
