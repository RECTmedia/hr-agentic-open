"use client";

import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { createBrowserClient } from "@/lib/supabase/client";

// Tables published to Supabase Realtime (supabase/migrations/20261209000023_realtime.sql).
export type LiveTable = "applications" | "confirmations" | "interviews" | "interview_slots" | "jobs" | "stage_events" | "whatsapp_messages" | "email_messages"
  | "chat_sessions" | "pending_actions"; // the last two: each user's own chats and cards (20261209000028)
export type Watch = { table: LiveTable; filter?: string }; // filter: Realtime's "column=eq.value"

// Calls onChange (at most once per `delayMs`) when a watched row is inserted, updated or deleted. Realtime only sends rows
// the signed-in user may read; if it can't connect, nothing happens and the page works as before.
export function useRealtime(watch: Watch[], onChange: () => void, delayMs = 600) {
  const latest = useRef(onChange);
  useEffect(() => { latest.current = onChange; }, [onChange]);
  const key = JSON.stringify(watch);
  useEffect(() => {
    if (key === "[]") return; // nothing to watch (yet): no channel
    const supabase = createBrowserClient();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const fire = () => {
      clearTimeout(timer);
      timer = setTimeout(() => latest.current(), delayMs); // a burst of writes (a screening run) refreshes once
    };
    const channel = supabase.channel(`live-${crypto.randomUUID()}`);
    for (const w of JSON.parse(key) as Watch[]) {
      channel.on("postgres_changes", { event: "*", schema: "public", table: w.table, ...(w.filter ? { filter: w.filter } : {}) }, fire);
    }
    let stopped = false;
    // Join as the signed-in user: a channel joined before the cookie session is read joins as anon, and RLS then
    // filters out every change.
    supabase.auth.getSession().then(async ({ data }) => {
      if (stopped) return;
      if (data.session) await supabase.realtime.setAuth(data.session.access_token);
      if (!stopped) channel.subscribe();
    });
    return () => {
      stopped = true;
      clearTimeout(timer);
      supabase.removeChannel(channel);
    };
  }, [key, delayMs]);
}

// Re-reads a server-rendered page when its data changes.
export function LiveRefresh({ watch }: { watch: Watch[] }) {
  const router = useRouter();
  useRealtime(watch, () => router.refresh());
  return null;
}
