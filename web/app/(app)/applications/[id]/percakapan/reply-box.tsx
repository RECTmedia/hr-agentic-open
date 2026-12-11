"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, apiMessage } from "@/lib/api";

type Conversation = "agent" | "waiting_hr" | "hr";
type Channel = "whatsapp" | "email" | "web";
const LABEL: Record<Channel, string> = { whatsapp: "WhatsApp", email: "Email", web: "Chat karir" };

const STATE: Record<Conversation, { tone: string; icon: string; text: string }> = {
  agent: { tone: "sunk", icon: "smart_toy", text: "Agent HR yang menjawab percakapan ini. Bila Anda membalas, percakapan pindah ke Anda." },
  waiting_hr: {
    tone: "bg-clay-tint text-clay", icon: "front_hand",
    text: "Agent HR menyerahkan percakapan ini ke HR: perlu jawaban atau keputusan Anda.",
  },
  hr: { tone: "bg-teal-tint text-teal", icon: "support_agent", text: "Ditangani HR. Agent HR diam di percakapan ini." },
};
const RULE = "Bila HR belum membalas 12 jam setelah pesan terakhir kandidat, Agent HR menjawab sekali. Setelah 3 hari tanpa pesan, percakapan kembali ke Agent HR.";

// HR takes the conversation over (20261209000029): reply on the chosen channel, or hand it back to the agent.
// canAct: HR; the CEO sees the state only.
export function ReplyBox({ applicationId, conversation, channels, initialChannel, canAct, optedOut, reason }: {
  applicationId: string;
  conversation: Conversation;
  channels: Record<Channel, boolean>;
  initialChannel: Channel;
  canAct: boolean;
  optedOut: boolean;
  reason?: string | null; // why the agent handed it over (8 Dec 2026)
}) {
  const router = useRouter();
  const [channel, setChannel] = useState<Channel>(channels[initialChannel] ? initialChannel : channels.whatsapp ? "whatsapp" : "email");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"send" | "back" | null>(null);
  const [note, setNote] = useState<{ error: boolean; text: string } | null>(null);
  const state = STATE[conversation];
  const reachable = channels.whatsapp || channels.email || channels.web;

  async function send(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !text.trim()) return;
    setBusy("send");
    setNote(null);
    try {
      await api(`/applications/${applicationId}/reply`, { method: "POST", body: JSON.stringify({ channel, text: text.trim() }) });
      setText("");
      setNote({ error: false, text: `Terkirim lewat ${LABEL[channel]}.` });
      router.refresh();
    } catch (err) {
      setNote({ error: true, text: apiMessage(err) });
    }
    setBusy(null);
  }

  async function handBack() {
    if (busy) return;
    setBusy("back");
    setNote(null);
    try {
      await api(`/applications/${applicationId}/hand-back`, { method: "POST" });
      setNote({ error: false, text: "Percakapan dikembalikan ke Agent HR." });
      router.refresh();
    } catch (err) {
      setNote({ error: true, text: apiMessage(err) });
    }
    setBusy(null);
  }

  return (
    <section aria-labelledby="reply-title" className="card p-4 flex flex-col gap-3">
      <h2 id="reply-title" className="font-semibold">Balas kandidat</h2>
      <div className={`rounded-md px-3 py-2 text-sm flex items-start gap-2 ${state.tone}`}>
        <span className="ms sm mt-0.5" aria-hidden="true">{state.icon}</span>
        <p>
          {state.text}
          {conversation !== "agent" && reason && <span className="block mt-1 font-semibold break-words">Alasan: {reason}</span>}
          {conversation !== "agent" && <span className="block mt-1 opacity-90">{RULE}</span>}
        </p>
      </div>
      {canAct && conversation !== "agent" && (
        <button type="button" className="btn btn-ghost self-start" aria-disabled={!!busy} onClick={handBack}>
          <span className="ms sm" aria-hidden="true">smart_toy</span>{busy === "back" ? "Memproses…" : "Kembalikan ke Agent"}
        </button>
      )}
      {canAct && (optedOut ? (
        <p className="text-sm text-clay">Kandidat membalas STOP: tidak bisa dihubungi lagi.</p>
      ) : !reachable ? (
        <p className="text-sm muted">Kandidat belum punya nomor WhatsApp atau email.</p>
      ) : (
        <form onSubmit={send} className="flex flex-col gap-2">
          <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
            <legend className="sr-only">Kirim lewat</legend>
            <span className="muted" aria-hidden="true">Kirim lewat</span>
            {(["whatsapp", "email", "web"] as const).map((c) => (
              <label key={c} className={`flex items-center gap-1.5 min-h-10 ${channels[c] ? "" : "muted"}`}>
                <input type="radio" name="channel" value={c} checked={channel === c} disabled={!channels[c]} onChange={() => setChannel(c)} />
                {LABEL[c]}
                {!channels[c] && <span className="text-xs">{c === "web" ? "(belum pernah masuk)" : "(tidak ada)"}</span>}
              </label>
            ))}
          </fieldset>
          <label htmlFor="hr-reply" className="sr-only">Pesan untuk kandidat</label>
          <textarea
            id="hr-reply"
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={3}
            maxLength={2000}
            placeholder="Tulis balasan untuk kandidat…"
            className="composer w-full rounded-lg border rule p-3 text-base leading-relaxed resize-y"
            style={{ background: "var(--card)" }}
          />
          <button type="submit" className="btn btn-primary self-end" aria-disabled={!!busy || !text.trim()}>
            <span className="ms sm" aria-hidden="true">send</span>{busy === "send" ? "Mengirim…" : "Kirim balasan"}
          </button>
        </form>
      ))}
      <p role="status" className={`text-sm ${note?.error ? "text-clay" : "muted"}`}>{note?.text ?? ""}</p>
    </section>
  );
}
