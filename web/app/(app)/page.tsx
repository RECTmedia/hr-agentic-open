import { Suspense } from "react";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";

export const metadata = { title: "Agent HR" };

// After login: Agent HR. The chat itself lives in the layout (AgentChatDock), so a conversation survives moving to
// another page; on "/" it fills the page. ?chat=<id> opens a saved chat, ?job=<id> starts one about a job.
async function SignedIn() {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  return null;
}

export default function AgentHomePage() {
  return (
    <Suspense>
      <SignedIn />
    </Suspense>
  );
}
