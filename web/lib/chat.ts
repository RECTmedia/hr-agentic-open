import { api } from "@/lib/api";
import type { ReportKind } from "@/lib/reports";
import { createBrowserClient } from "@/lib/supabase/client";

export type Card = {
  id: string;
  kind: string;
  summary: string;
  items: { id: string; label: string }[];
  // Reject cards: random candidates with the failed must-have and its CV quote, picked by code.
  examples?: { id: string; label: string; reason: string | null; evidence: string | null }[] | null;
  status: "pending" | "running" | "done" | "failed" | "cancelled";
  // done: what ran and what was skipped (a drafted job also links to it); failed: the error.
  result: { done?: string[]; skipped?: { id: string; label: string; reason: string }[]; link?: string; error?: string; apps?: Record<string, string> } | null;
};

export type StagedFile = { file_id: string; filename: string };

// A report the assistant made; job_id is null for the attention report.
export type Report = { kind: ReportKind; job_id: string | null; title: string; filename_pdf: string; filename_xlsx: string };

// at: when the message was written (ISO); null for chats from before times were kept.
export type Entry = ({ type: "user" | "assistant"; text: string } | { type: "card"; card: Card } | { type: "report"; report: Report }) & {
  at?: string | null;
};

export type ChatEvent =
  | { event: "token"; text: string }
  | { event: "card"; card: Card }
  | { event: "report"; report: Report }
  | { event: "done" }
  | { event: "error"; message: string };

const ANSWER_FAILED = "Agent HR tidak bisa menjawab. Coba lagi.";

// answering: a reply is still being written on the server (HR closed the page mid-answer, or another tab asked).
export const getSession = (id: string) =>
  api<{ id: string; entries: Entry[]; answering?: boolean }>(`/chat/sessions/${encodeURIComponent(id)}`);

export const deleteSession = (id: string) => api<{ deleted: string }>(`/chat/sessions/${encodeURIComponent(id)}`, { method: "DELETE" });

// The sidebar's recent chats; title is the chat's first message, cut to 60 characters.
export const listSessions = () => api<{ id: string; title: string; updated_at: string }[]>("/chat/sessions");

export async function newSession(): Promise<string> {
  return (await api<{ id: string }>("/chat/sessions", { method: "POST" })).id;
}

// excluded: item ids HR took out of the card; they are skipped and listed as taken out.
export const confirmCard = (id: string, excluded: string[] = []) =>
  api<Card>(`/chat/actions/${id}/confirm`, excluded.length ? { method: "POST", body: JSON.stringify({ excluded_item_ids: excluded }) } : { method: "POST" });
export const cancelCard = (id: string) => api<Card>(`/chat/actions/${id}/cancel`, { method: "POST" });

// Nothing is screened yet: the message names the files and the assistant prepares a card for them.
export async function stageFiles(sessionId: string, files: FileList) {
  const body = new FormData();
  for (const f of files) body.append("files", f);
  return api<{ files: StagedFile[]; rejected: { filename: string; reason: string }[] }>(`/chat/sessions/${sessionId}/files`, {
    method: "POST",
    body,
  });
}

// The line the assistant reads a staged file from (the API's attach tool documents this exact form).
export const attachedLine = (f: StagedFile) => `Attached: ${f.filename} (${f.file_id})`;

// The file names a user message attached, and the text without those lines. The file_id is the server's shape
// (chat/<session uuid>/<32 hex>), so a filename with brackets in it still parses and anything else stays text.
export function splitAttached(text: string): { text: string; files: string[] } {
  const files: string[] = [];
  const rest = text.split("\n").filter((line) => {
    const m = /^Attached: (.+) \(chat\/[0-9a-f-]{36}\/[0-9a-f]{32}\)$/.exec(line);
    if (m) files.push(m[1]);
    return !m;
  });
  return { text: rest.join("\n").trim(), files };
}

// api() reads the whole body as JSON, so the event stream gets its own fetch with the same token and base URL.
export async function streamMessage(sessionId: string, text: string, jobId: string | undefined, onEvent: (e: ChatEvent) => void) {
  const { data } = await createBrowserClient().auth.getSession();
  const headers = new Headers({ "Content-Type": "application/json" });
  if (data.session) headers.set("Authorization", `Bearer ${data.session.access_token}`);

  const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/chat/sessions/${sessionId}/messages`, {
    method: "POST",
    headers,
    body: JSON.stringify({ text, job_id: jobId }),
  });
  if (!res.ok || !res.body) {
    const detail: unknown = await res.json().then((b) => b.detail, () => undefined);
    // Same error shape as api(), so apiMessage() reads it (409 busy, 404 not found).
    throw Object.assign(new Error(typeof detail === "string" ? detail : res.statusText), { status: res.status, detail });
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  // shortcut: handles LF line endings and the first data: line of each event only, which is what the API sends. Use a
  // full SSE parser if this ever reads another server.
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let end;
    while ((end = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, end);
      buf = buf.slice(end + 2);
      // [^\n] and not ".": JSON may carry a raw U+2028, which "." and "$" treat as a line end.
      const name = /^event: ?([^\n]*)/m.exec(block)?.[1];
      const json = /^data: ?([^\n]*)/m.exec(block)?.[1];
      if (!name || !json) continue;
      const payload = JSON.parse(json);
      onEvent((name === "card" || name === "report" ? { event: name, [name]: payload } : { event: name, ...payload }) as ChatEvent);
      if (name === "done" || name === "error") return;
    }
  }
  // The connection closed before the answer finished.
  onEvent({ event: "error", message: ANSWER_FAILED });
}
