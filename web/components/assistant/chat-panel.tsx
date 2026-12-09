"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { AiLabel } from "@/components/ai-label";
import { ActionCard } from "@/components/assistant/action-card";
import { Markdown } from "@/components/assistant/markdown";
import { bubbleTime, formatWhen } from "@/lib/time";
import { useRealtime } from "@/lib/realtime";
import { ReportCard } from "@/components/assistant/report-card";
import { apiMessage } from "@/lib/api";
import {
  attachedLine,
  getSession,
  newSession,
  splitAttached,
  stageFiles,
  streamMessage,
  type Card,
  type Entry,
  type StagedFile,
} from "@/lib/chat";

// No retry when trying again cannot help (a file upload is picked again; a long message needs fewer files).
type Problem = { message: string; retry?: "load" | "send" };

// Example commands, each one a chat tool can do (api/app/chat/tools.py). Job-scoped ones need the board's job.
// A text ending in a space is a sentence for HR to finish (a position, names).
const EXAMPLES = [
  { text: "Apa yang harus saya kerjakan hari ini?", label: "Tugas saya hari ini", icon: "checklist", act: false, job: false },
  { text: "Cari kandidat untuk posisi ", label: "Cari kandidat untuk posisi…", icon: "person_search", act: false, job: false },
  { text: "Ringkas status pipeline semua lowongan", label: "Ringkasan pipeline", icon: "monitoring", act: false, job: false },
  { text: "Bandingkan kandidat ", label: "Bandingkan kandidat…", icon: "compare_arrows", act: false, job: false },
  { text: "Wawancara hari ini", label: "Wawancara hari ini", icon: "event", act: false, job: false },
  { text: "Tolak yang belum memenuhi syarat", label: "Tolak yang belum memenuhi syarat", icon: "person_remove", act: true, job: true },
  { text: "Ambil 10 CV dari portal", label: "Ambil 10 CV dari portal", icon: "download", act: true, job: true },
];

const MAX_MESSAGE = 4000; // the API's limit, the Attached lines included

// Live, one answer is one bubble (separate model calls are joined by a "\n\n" token); the saved history keeps each
// model call apart, so join them the same way and a reload looks like the live view.
function joinReplies(entries: Entry[]): Entry[] {
  const out: Entry[] = [];
  for (const e of entries) {
    const last = out[out.length - 1];
    if (e.type === "assistant" && last?.type === "assistant") out[out.length - 1] = { type: "assistant", text: `${last.text}\n\n${e.text}`, at: e.at ?? last.at };
    else out.push(e);
  }
  return out;
}

// The reply being streamed sits last; drop it when the answer ended without text (only a card, or an error).
function dropEmptyReply(entries: Entry[]): Entry[] {
  const last = entries[entries.length - 1];
  return last?.type === "assistant" && !last.text.trim() ? entries.slice(0, -1) : entries;
}

// The bubble's time, with the full date for a screen reader and on hover.
function Time({ at }: { at?: string | null }) {
  if (!at) return null;
  return <time dateTime={at} title={formatWhen(at)} className="text-xs font-normal muted num">{bubbleTime(at)}</time>;
}

// While the agent works: three dots in a reply bubble (still when the system asks for less motion).
function Thinking() {
  return (
    <span className="flex items-center gap-3 muted">
      <span className="thinking-dots" aria-hidden="true"><span /><span /><span /></span>
      Agent HR sedang menyiapkan jawaban…
    </span>
  );
}

function Reply({ text, live, at }: { text: string; live: boolean; at?: string | null }) {
  return (
    <div className="flex items-start gap-3">
      <span className="icon-tile w-8! h-8! max-sm:hidden" style={{ background: "var(--mark)", color: "var(--mark-ink)" }} aria-hidden="true">
        <span className="ms sm">auto_awesome</span>
      </span>
      <div className="min-w-0 flex-1 flex flex-col items-start gap-2">
        <p className="flex items-center gap-2 text-sm font-semibold">Agent HR <AiLabel>Jawaban AI</AiLabel> <Time at={at} /></p>
        {/* Busy while it streams, so a screen reader reads the finished reply once instead of every token. */}
        {/* a card of its own, so the agent's words stand apart from the page and from HR's teal bubbles */}
        <div aria-live="polite" aria-busy={live} className="w-full rounded-2xl rounded-tl-md border rule px-4 py-3" style={{ background: "var(--card)" }}>
          {text.trim() ? <Markdown text={text.trim()} /> : <Thinking />}
        </div>
      </div>
    </div>
  );
}

// A file's name with a PDF or image icon; the stored file id is never shown.
function FileName({ name }: { name: string }) {
  return (
    <>
      <span className="ms sm text-clay" aria-hidden="true">{/\.pdf$/i.test(name) ? "picture_as_pdf" : "image"}</span>
      <span className="truncate min-w-0" title={name}>{name}</span>
    </>
  );
}

// The Attached lines of a message show as file chips above what the user wrote.
function UserMessage({ text, at }: { text: string; at?: string | null }) {
  const { text: said, files } = splitAttached(text);
  return (
    <div className="self-end max-w-[85%] flex flex-col items-end gap-2">
      {files.length > 0 && (
        <ul aria-label="File terlampir" className="flex flex-wrap justify-end gap-2 max-w-full">
          {files.map((name, i) => (
            <li key={i} className="chip max-w-full" style={{ color: "var(--ink)" }}><FileName name={name} /></li>
          ))}
        </ul>
      )}
      {said && <p className="max-w-full rounded-2xl rounded-br-md bg-teal-tint px-4 py-2.5 text-base leading-relaxed whitespace-pre-wrap break-words">{said}</p>}
      <Time at={at} />
    </div>
  );
}

// "Chat baru" from anywhere: an empty chat even when the URL stays "/".
export const NEW_AGENT_CHAT = "new-agent-chat";
// A message was saved: the sidebar's recent chats read again.
export const CHATS_CHANGED = "agent-chats-changed";

// Opens the docked chat from any page (Tim Agent's Chat button).
export const OPEN_AGENT_HR = "open-agent-hr";
// detail: whether the chat now sits beside the page (xl and up), so the sidebar folds its panel to make room.
export const AGENT_DOCKED = "agent-docked";
// detail: the open chat's session id (null before its first message), so the sidebar highlights it.
export const CHAT_ACTIVE = "agent-chat-active";
export const activeChat: { id: string | null } = { id: null }; // the latest CHAT_ACTIVE, for a list that mounts later

// Off "/" or a saved chat, the link opens "/"; on "/" itself the event empties the page. Docked, it only empties the dock.
export function NewChatLink({ className, docked }: { className: string; docked?: boolean }) {
  const inner = <><span className="ms" aria-hidden="true">add_comment</span>Chat baru</>;
  const fresh = () => window.dispatchEvent(new Event(NEW_AGENT_CHAT));
  return docked ? (
    <button type="button" className={className} onClick={fresh}>{inner}</button>
  ) : (
    <Link href="/" className={className} onClick={fresh}>{inner}</Link>
  );
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const JOB_PAGE = /^\/jobs\/([0-9a-f-]{36})(?:\/|$)/i;

// One Agent HR chat for every signed-in page, mounted once in the layout so a conversation survives navigation.
// On "/" it is the page; elsewhere it docks on the right (a full-screen pop-up below lg), opened by a button.
// "/?chat=<id>" opens a saved chat and "/?job=<id>" starts one about a job; on a job's board the chat asks about that job.
// canAct: HR. The CEO reads the chat and its cards but cannot confirm actions or attach files.
export function AgentChatDock({ canAct, jobs }: { canAct: boolean; jobs: { id: string; title: string }[] }) {
  const path = usePathname();
  const params = useSearchParams();
  const home = path === "/";
  const docked = !home;
  const pick = (k: string) => {
    const v = home ? params.get(k) : null;
    return v && UUID.test(v) ? v : null;
  };
  const chatParam = pick("chat");
  const jobParam = pick("job");
  const [sel, setSel] = useState({ n: 0, chat: chatParam, job: jobParam });
  const [seen, setSeen] = useState({ chatParam, jobParam });
  const [own, setOwn] = useState<string | null>(null); // the session this chat made itself (the URL then names it)
  const [open, setOpenState] = useState(false);
  const fab = useRef<HTMLButtonElement>(null);
  // Focus follows the panel: into the message box when it opens, back to the opening button when it closes.
  const setOpen = useCallback((next: boolean) => {
    setOpenState(next);
    setTimeout(() => (next ? document.getElementById("chat-message") : fab.current)?.focus(), 0);
  }, []);
  // A link to another saved chat or job starts over; leaving "/" or coming back to this chat keeps it.
  if (chatParam !== seen.chatParam || jobParam !== seen.jobParam) {
    setSeen({ chatParam, jobParam });
    if ((chatParam && chatParam !== own && chatParam !== sel.chat) || (jobParam && jobParam !== sel.job)) {
      setSel({ n: sel.n + 1, chat: chatParam, job: jobParam });
    }
  }

  useEffect(() => {
    const fresh = () => {
      setSel((s) => ({ n: s.n + 1, chat: null, job: null }));
      setOwn(null);
    };
    const show = () => setOpen(true);
    window.addEventListener(NEW_AGENT_CHAT, fresh);
    window.addEventListener(OPEN_AGENT_HR, show);
    return () => {
      window.removeEventListener(NEW_AGENT_CHAT, fresh);
      window.removeEventListener(OPEN_AGENT_HR, show);
    };
  }, [setOpen]);

  useEffect(() => {
    const beside = docked && open && window.matchMedia("(min-width: 1280px)").matches;
    window.dispatchEvent(new CustomEvent(AGENT_DOCKED, { detail: beside }));
  }, [docked, open]);

  // The open chat, wherever HR is: the sidebar highlights it, and back on "/" the address names it again (a reload
  // reopens it). replaceState: the router would remount the chat.
  const active = own ?? sel.chat;
  useEffect(() => {
    activeChat.id = active;
    window.dispatchEvent(new CustomEvent(CHAT_ACTIVE, { detail: active }));
    if (home && active && new URLSearchParams(window.location.search).get("chat") !== active) {
      const q = new URLSearchParams({ chat: active, ...(sel.job ? { job: sel.job } : {}) });
      window.history.replaceState(null, "", `/?${q}`);
    }
  }, [active, home, sel.job]);

  const pageJob = JOB_PAGE.exec(path)?.[1];
  const jobId = (!home && pageJob) || sel.job;
  const job = jobId ? { id: jobId, title: jobs.find((j) => j.id === jobId)?.title ?? "Lowongan ini" } : undefined;
  return (
    <>
      {docked && !open && (
        <button ref={fab} type="button" className="btn btn-primary fixed bottom-5 right-5 z-40" style={{ boxShadow: "var(--shadow)" }} onClick={() => setOpen(true)}>
          <span className="ms" aria-hidden="true">auto_awesome</span>Tanya Agent HR
        </button>
      )}
      {/* One element in one place whatever the mode, so the chat is never remounted; only its role and size change. */}
      <div
        role={home ? "main" : "complementary"}
        aria-label={home ? undefined : "Agent HR"}
        className={`order-last flex flex-col min-w-0 ${
          home
            ? "flex-1 h-[calc(100dvh-3.5rem)] lg:h-dvh"
            : open
              ? // full screen below lg, a pop-up panel over the page's right side below xl, beside the page from xl
                "fixed inset-0 z-50 lg:left-auto lg:w-[420px] lg:border-l rule lg:shadow-[var(--shadow)] " +
                "xl:static xl:z-auto xl:h-dvh xl:w-[440px] xl:shrink-0 xl:shadow-none"
              : "hidden"
        }`}
        style={{ background: "var(--paper)" }}
        onClickCapture={(e) => {
          // A link in the chat opens its page beside the chat on a wide screen; a pop-up gets out of the way.
          // (the page's state only: focus stays where the click put it)
          if ((e.target as HTMLElement).closest("a[href]")) setOpenState(window.matchMedia("(min-width: 1280px)").matches);
        }}
        onKeyDown={(e) => {
          if (e.key === "Escape" && docked) setOpen(false);
        }}
      >
        <Chat key={sel.n} canAct={canAct} job={job} chatId={sel.chat ?? undefined} docked={docked} onSession={setOwn} onClose={() => setOpen(false)} />
      </div>
    </>
  );
}

type ChatProps = {
  job?: { id: string; title: string };
  canAct: boolean;
  chatId?: string;
  docked: boolean;
  onSession: (id: string) => void;
  onClose: () => void;
};

function Chat({ job, canAct, chatId, docked, onSession, onClose }: ChatProps) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [loadState, setLoadState] = useState<"loading" | "ready" | "failed">(chatId ? "loading" : "ready");
  const [streaming, setStreaming] = useState(false);
  const [starting, setStarting] = useState(false); // a new session is being made
  const [uploading, setUploading] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [draft, setDraft] = useState("");
  const [staged, setStaged] = useState<StagedFile[]>([]);
  const [rejected, setRejected] = useState<{ filename: string; reason: string }[]>([]);
  const sid = useRef<string | null>(chatId ?? null); // null until the first message or attachment creates the session
  const [liveId, setLiveId] = useState<string | null>(chatId ?? null); // the session watched for changes elsewhere
  const streamingNow = useRef(false); // the live refresh waits while this tab streams a reply
  const [elsewhere, setElsewhere] = useState(false); // the server is still writing a reply this tab did not ask for here
  const lastText = useRef("");
  const input = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement | null>(null);
  const stick = useRef(true); // follow new messages until the user scrolls up

  // Buttons that stay on screen use aria-disabled plus this guard, not disabled, so keyboard focus stays on them.
  const busy = streaming || starting || uploading || elsewhere || loadState !== "ready";
  // Nothing said yet: the landing with the big composer.
  const landing = entries.length === 0 && loadState === "ready";
  const hero = landing && !docked; // the big centred start; docked, the start sits in the panel's conversation area
  const Heading = docked ? "h2" : "h1"; // docked, the page beside it owns the h1

  // The list mounts when the first message leaves the landing, or with a saved chat: start at the newest message.
  const attachList = useCallback((el: HTMLDivElement | null) => {
    list.current = el;
    stick.current = true;
    el?.scrollTo({ top: el.scrollHeight });
  }, []);

  useEffect(() => {
    if (stick.current) list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [entries, problem]);

  function loaded(s: { entries: Entry[]; answering?: boolean }) {
    setEntries(joinReplies(s.entries));
    setElsewhere(!!s.answering);
    setLoadState("ready");
  }

  // A reply still being written (the page was closed mid-answer): Realtime brings it; this check is the fallback.
  useEffect(() => {
    if (!elsewhere || !liveId) return;
    const timer = setInterval(() => {
      if (!streamingNow.current) getSession(liveId).then(loaded, () => {});
    }, 5000);
    return () => clearInterval(timer);
  }, [elsewhere, liveId]);
  function loadFailed(e: unknown) {
    setProblem({ message: apiMessage(e), retry: "load" });
    setLoadState("failed");
  }

  // chatId is fixed for this mount: the page keys the chat on it.
  useEffect(() => {
    if (chatId) getSession(chatId).then(loaded, loadFailed);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Live: a message or card changed in another tab or device, or a card finished running: read the chat again,
  // quietly. Not while this tab streams a reply (that reply is still arriving here).
  useRealtime(
    liveId ? [{ table: "chat_sessions", filter: `id=eq.${liveId}` }, { table: "pending_actions", filter: `session_id=eq.${liveId}` }] : [],
    () => {
      if (!streamingNow.current && liveId) getSession(liveId).then(loaded, () => {}); // a failed refresh keeps what is shown
    },
  );

  function reload() {
    if (!sid.current) return;
    setLoadState("loading");
    setProblem(null);
    getSession(sid.current).then(loaded, loadFailed);
  }

  // Made on first use, by a message or an attachment. busy covers it, so Send waits for it.
  async function session(): Promise<string> {
    if (!sid.current) {
      setStarting(true);
      try {
        sid.current = await newSession();
        onSession(sid.current);
        setLiveId(sid.current);
        // Each chat is its own session: the address names it now, so a reload or a shared link reopens this chat.
        // replaceState, not the router: the page keeps this mount (and a reply streaming into it).
        if (window.location.pathname === "/") {
          const q = new URLSearchParams({ chat: sid.current, ...(job ? { job: job.id } : {}) });
          window.history.replaceState(null, "", `/?${q}`);
        }
      } finally {
        setStarting(false);
      }
    }
    return sid.current;
  }

  // again: Try again sends the same message, whose bubble is already on screen.
  async function send(text: string, again = false) {
    lastText.current = text;
    stick.current = true;
    setProblem(null);
    setStreaming(true);
    streamingNow.current = true;
    const mine: Entry[] = again ? [] : [{ type: "user", text, at: new Date().toISOString() }];
    setEntries((es) => [...es, ...mine, { type: "assistant", text: "" }]);
    try {
      await streamMessage(await session(), text, job?.id, (e) => {
        if (e.event === "token") {
          setEntries((es) => {
            const last = es[es.length - 1];
            return last?.type === "assistant" ? [...es.slice(0, -1), { type: "assistant", text: last.text + e.text }] : [...es, { type: "assistant", text: e.text }];
          });
        } else if (e.event === "card" || e.event === "report") {
          const entry: Entry = e.event === "card" ? { type: "card", card: e.card } : { type: "report", report: e.report };
          // Text after a card is a new bubble below it, as in the saved history.
          setEntries((es) => [...dropEmptyReply(es), entry, { type: "assistant", text: "" }]);
        } else if (e.event === "error") {
          setProblem({ message: e.message, retry: "send" });
        }
      });
    } catch (e) {
      setProblem({ message: apiMessage(e), retry: "send" });
    }
    // what this answer added gets its time now; a reload shows the times the server saved
    const done = new Date().toISOString();
    setEntries((es) => dropEmptyReply(es).map((e) => (e.at ? e : { ...e, at: done })));
    setStreaming(false);
    streamingNow.current = false;
    // once more from the server: a card this answer replaced shows as replaced, and the saved times come in
    if (sid.current) getSession(sid.current).then(loaded, () => {});
    window.dispatchEvent(new Event(CHATS_CHANGED));
  }

  async function attach(files: FileList | null) {
    if (busy || !files?.length) return;
    setUploading(true);
    setRejected([]);
    setProblem((p) => (p?.retry ? p : null)); // an earlier upload error is stale; a message that can be retried stays
    try {
      const res = await stageFiles(await session(), files);
      setStaged((s) => [...s, ...res.files]);
      setRejected(res.rejected);
    } catch (e) {
      setProblem({ message: apiMessage(e) });
    }
    setUploading(false);
    if (picker.current) picker.current.value = "";
  }

  function unstage(fileId: string) {
    setStaged((s) => s.filter((f) => f.file_id !== fileId));
    input.current?.focus(); // the pressed button went with its chip
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const text = [draft.trim(), ...staged.map(attachedLine)].filter(Boolean).join("\n");
    if (busy || !text) return;
    if (text.length > MAX_MESSAGE) {
      setProblem({ message: "Pesan ini terlalu panjang dengan semua file ini. Hapus sebagian dan kirim di pesan kedua." });
      return;
    }
    setDraft("");
    setStaged([]);
    setRejected([]);
    send(text);
  }

  const updateCard = (card: Card) => {
    setEntries((es) => es.map((e) => (e.type === "card" && e.card.id === card.id ? { ...e, card } : e)));
    // after Jalankan or Abaikan the agent answers on its own (the result, the next step): show it thinking until then
    if (card.status !== "pending" && card.status !== "running") setElsewhere(true);
  };
  const retry = { load: reload, send: () => send(lastText.current, true) };
  const retryKind = problem?.retry;

  const jobChip = job && (
    <span className="chip min-w-0"><span className="sr-only">Lowongan: </span><span className="ms sm" aria-hidden="true">work</span><span className="truncate">{job.title}</span></span>
  );

  const alert = problem && (
    <div role="alert" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-clay">
      <span>{problem.message}</span>
      {retryKind && (
        <button
          type="button"
          className="btn btn-text"
          disabled={streaming || starting || uploading || loadState === "loading"}
          onClick={() => {
            (list.current ?? input.current)?.focus(); // this button goes away: keep focus near what it retries
            retry[retryKind]();
          }}
        >
          <span className="ms sm" aria-hidden="true">refresh</span>Coba lagi
        </button>
      )}
    </div>
  );

  // Docked, the chips only start a chat: during one the panel keeps its height for the conversation.
  const chips = (landing || (!draft && !docked)) && (
    <ul aria-label="Contoh perintah" className={`flex flex-wrap gap-2 ${hero ? "justify-center" : landing ? "" : "max-sm:hidden"}`}>
      {EXAMPLES.filter((x) => (canAct || !x.act) && (job || !x.job)).map((x) => (
        <li key={x.text}>
          <button
            type="button"
            className="chip px-3! py-1.5! text-sm whitespace-normal text-left max-sm:min-h-11 hover:bg-[var(--line)] focus-visible:outline-2 focus-visible:outline-offset-2"
            style={{ color: "var(--ink)" }}
            onClick={() => {
              setDraft(x.text); // filled, not sent: HR can add a name or a number first
              input.current?.focus();
            }}
          >
            <span className="ms sm" aria-hidden="true">{x.icon}</span>{x.label}
          </button>
        </li>
      ))}
    </ul>
  );

  const composer = (
    <form onSubmit={submit} className="flex flex-col gap-2">
      {staged.length > 0 && (
        // p-1 -m-1: room for the focus ring inside the scroll box
        <ul aria-label="File yang akan dikirim" className="flex flex-wrap gap-2 max-h-24 overflow-y-auto p-1 -m-1">
          {staged.map((f) => (
            <li key={f.file_id} className="chip max-w-full" style={{ color: "var(--ink)", paddingRight: 2 }}>
              <FileName name={f.filename} />
              <button
                type="button"
                className="btn btn-text neutral w-6 h-6"
                style={{ minHeight: 0, padding: 0 }}
                aria-label={`Hapus ${f.filename}`}
                onClick={() => unstage(f.file_id)}
              >
                <span className="ms sm" aria-hidden="true">close</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {rejected.length > 0 && (
        <div role="alert" className="rounded-md px-3 py-2 text-sm bg-clay-tint">
          <p className="font-semibold text-clay">
            {rejected.length} file tidak ditambahkan
          </p>
          <ul className="mt-1 flex flex-col gap-0.5">
            {rejected.map((r, i) => (
              <li key={i} className="break-words">{r.filename}: {r.reason}</li>
            ))}
          </ul>
        </div>
      )}
      <label htmlFor="chat-message" className="sr-only">Pesan untuk Agent HR (Enter mengirim, Shift+Enter baris baru)</label>
      <div
        className="composer flex flex-col gap-3 rounded-xl border rule p-3"
        style={{ background: "var(--card)", boxShadow: hero ? "var(--shadow)" : undefined }}
      >
        <textarea
          id="chat-message"
          ref={input}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
          rows={hero ? 3 : 2}
          maxLength={MAX_MESSAGE}
          autoComplete="off"
          placeholder="Tanya atau minta sesuatu, mis. “Cari kandidat untuk posisi Admin Gudang di Semarang”"
          // the box's border shows focus instead (theme.css .composer); inline, as the global focus outline is unlayered
          style={{ outline: "none" }}
          className="w-full min-w-0 resize-none bg-transparent text-base leading-relaxed py-1 px-1"
        />
        <div className="flex items-center gap-2">
          {canAct && (
            <>
              <input ref={picker} type="file" accept=".pdf,image/*" multiple hidden onChange={(e) => attach(e.target.files)} />
              <button
                type="button"
                className="btn btn-ghost"
                aria-disabled={busy}
                onClick={() => {
                  if (!busy) picker.current?.click();
                }}
              >
                <span className="ms" aria-hidden="true">attach_file</span>Lampirkan CV
              </button>
            </>
          )}
          <button type="submit" className="btn btn-primary ml-auto" aria-disabled={busy}>
            <span className="ms" aria-hidden="true">send</span>Kirim
          </button>
        </div>
      </div>
      <div className="text-xs muted flex flex-wrap items-center justify-between gap-x-3">
        <p className="flex items-center gap-1.5">
          <span className="ms sm" aria-hidden="true">verified_user</span>Agent tidak menjalankan apa pun sebelum Anda setujui.
        </p>
        <p role="status">{uploading ? "Mengunggah file…" : ""}</p>
      </div>
    </form>
  );

  if (hero) {
    return (
      <div className="flex-1 min-h-0 overflow-y-auto flex flex-col px-4 sm:px-6 py-10">
        <div className="w-full max-w-3xl m-auto flex flex-col gap-5">
          {job && <p className="self-center max-w-full flex">{jobChip}</p>}
          <div className="flex flex-col gap-2 text-center">
            <h1 className="text-2xl sm:text-3xl font-bold tracking-tight">Apa yang bisa dibantu hari ini?</h1>
            <p className="muted">Tanya soal lowongan dan kandidat, atau minta Agent HR mengerjakan sesuatu.</p>
          </div>
          {composer}
          {chips}
          {alert}
        </div>
      </div>
    );
  }

  return (
    // The panel does not scroll: the conversation does, between the header and the composer.
    <div className="flex-1 min-h-0 flex flex-col">
      <header className="shrink-0 h-14 px-4 flex items-center gap-2 border-b rule">
        <Heading className="text-lg font-bold shrink-0">Agent HR</Heading>
        {jobChip}
        <NewChatLink docked={docked} className={`btn btn-ghost ml-auto shrink-0 ${docked ? "px-3!" : ""}`} />
        {docked && (
          <button type="button" className="btn btn-text neutral min-w-10" style={{ padding: 8 }} aria-label="Tutup Agent HR" title="Tutup" onClick={onClose}>
            <span className="ms" aria-hidden="true">close</span>
          </button>
        )}
      </header>
      <div
        ref={attachList}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
        role="region"
        aria-label="Percakapan"
        tabIndex={0}
        // contain: reaching the end of the conversation never scrolls the page behind; the focus frame sits inside
        className="relative flex-1 min-h-0 chat-scroll overflow-y-auto overscroll-contain"
      >
        <div className={`max-w-3xl mx-auto px-4 ${docked ? "py-5 gap-6" : "sm:px-6 py-8 gap-7"} flex flex-col`}>
          {loadState === "loading" && <p className="muted">Memuat chat…</p>}
          {landing && (
            <div className="flex flex-col gap-1">
              <p className="text-lg font-semibold">Apa yang bisa dibantu?</p>
              <p className="muted text-sm">Tanya soal halaman ini, lowongan atau kandidat. Halamannya tetap terbuka di sebelah.</p>
            </div>
          )}
          {entries.map((e, i) =>
            e.type === "user" ? (
              <UserMessage key={i} text={e.text} at={e.at} />
            ) : e.type === "card" ? (
              <ActionCard key={e.card.id} card={e.card} canAct={canAct} onChange={updateCard} />
            ) : e.type === "report" ? (
              <ReportCard key={i} report={e.report} />
            ) : (
              <Reply key={i} text={e.text} at={e.at} live={streaming && i === entries.length - 1} />
            ),
          )}
          {elsewhere && !streaming && <Reply text="" live />}
          {alert}
        </div>
      </div>
      <div className="shrink-0 border-t rule">
        <div className={`max-w-3xl mx-auto px-4 ${docked ? "" : "sm:px-6"} py-3 flex flex-col gap-2`}>
          {chips}
          {composer}
        </div>
      </div>
    </div>
  );
}
