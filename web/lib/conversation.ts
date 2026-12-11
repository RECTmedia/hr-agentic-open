import type { createClient } from "@/lib/supabase/server";

export type Message = {
  key: string;
  channel: "whatsapp" | "email" | "web"; // web: the /karir chat
  fromCandidate: boolean;
  fromHr: boolean; // HR wrote it (the reply box, or HR's message through Agent HR); else the agent
  body: string;
  subject: string | null;
  at: string;
  verified: boolean; // an email Cloudflare couldn't verify: maybe not the candidate (the agent ignored it)
};

// The candidate's WhatsApp and email messages in one timeline, oldest first. `last` keeps only the newest n.
export async function loadConversation(
  supabase: Awaited<ReturnType<typeof createClient>>,
  phone: string | null | undefined,
  email: string | null | undefined,
  last?: number,
): Promise<Message[]> {
  const [wa, mail] = await Promise.all([
    phone ? supabase.from("whatsapp_messages").select("id, direction, body, at, sent_by").eq("phone_e164", phone) : null,
    email ? supabase.from("email_messages").select("id, direction, body, subject, at, verified, sent_by, via").eq("address", email.toLowerCase()) : null,
  ]);
  if (wa?.error || mail?.error) throw new Error("Gagal memuat percakapan");
  const all: Message[] = [
    ...(wa?.data ?? []).map((m) => ({ key: `wa-${m.id}`, channel: "whatsapp" as const, fromCandidate: m.direction === "in", fromHr: m.sent_by === "hr", body: m.body, subject: null, at: m.at, verified: true })),
    ...(mail?.data ?? []).map((m) => ({ key: `em-${m.id}`, channel: m.via === "web" ? ("web" as const) : ("email" as const), fromCandidate: m.direction === "in", fromHr: m.sent_by === "hr", body: m.body, subject: m.subject, at: m.at, verified: m.verified })),
  ].sort((a, b) => a.at.localeCompare(b.at));
  return last ? all.slice(-last) : all;
}
