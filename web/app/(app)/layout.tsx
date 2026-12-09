import { Suspense } from "react";
import { AgentChatDock } from "@/components/assistant/chat-panel";
import { PageArea, Sidebar } from "@/components/sidebar";
import { LiveRefresh } from "@/lib/realtime";
import { createClient } from "@/lib/supabase/server";

async function SignedInNav() {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) return null; // the page itself sends them to /login
  const [profileRes, jobsRes] = await Promise.all([
    supabase.from("profiles").select("role").eq("id", auth.user.id).single(),
    supabase.from("jobs").select("id, title, status").neq("status", "closed").order("created_at", { ascending: false }).limit(30),
  ]);
  return (
    <>
      {/* The layout stays mounted across pages, so the job list follows changes here. */}
      <LiveRefresh watch={[{ table: "jobs" }]} />
      <Sidebar user={profileRes.data?.role === "ceo" ? "CEO" : "HR"} jobs={jobsRes.data ?? []} />
      <AgentChatDock canAct={profileRes.data?.role !== "ceo"} jobs={jobsRes.data ?? []} />
    </>
  );
}

// Every signed-in page: the sidebar (a menu button below lg), the page, and Agent HR. On "/" the chat is the page;
// elsewhere it docks on the right, so a page opened from the chat sits beside it.
export default function SignedInLayout({ children }: { children: React.ReactNode }) {
  return (
    // From lg the window never scrolls: the page and the chat each scroll in their own pane (below lg the page scrolls).
    // lg:flex-none: as a growing flex item it would stretch to its content and the window would scroll again.
    <div className="flex-1 flex flex-col lg:flex-row lg:flex-none lg:h-dvh lg:min-h-0 lg:overflow-hidden">
      <Suspense fallback={<div className="h-14 lg:h-dvh lg:w-[76px] shrink-0 border-b lg:border-b-0 lg:border-r rule" />}>
        <SignedInNav />
      </Suspense>
      {/* PageArea reads the path (to step aside on "/"), so it waits in its own boundary */}
      <Suspense fallback={<div className="flex-1" />}>
        <PageArea>{children}</PageArea>
      </Suspense>
    </div>
  );
}
