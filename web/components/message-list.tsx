import type { Message } from "@/lib/conversation";
import { formatWhen } from "@/lib/time";

// One timeline for WhatsApp and email: the candidate on the left, Agent Kandidat (or HR) on the right.
export function MessageList({ messages, name }: { messages: Message[]; name: string }) {
  return (
    <ol className="flex flex-col gap-2" aria-label="Pesan">
      {messages.map((m) => (
        <li key={m.key} className={`max-w-[85%] card p-3 flex flex-col gap-1 ${m.fromCandidate ? "self-start" : "self-end bg-teal-tint"}`}>
          <p className="text-xs muted flex flex-wrap items-center gap-x-1">
            <span className="ms sm" aria-hidden="true">{{ whatsapp: "chat", email: "mail", web: "forum" }[m.channel]}</span>
            {{ whatsapp: "WhatsApp", email: "Email", web: "Chat karir" }[m.channel]} · {m.fromCandidate ? name : m.fromHr ? "HR" : "Agent Kandidat"} · {formatWhen(m.at)}
          </p>
          {!m.verified && (
            <span className="chip chip-clay self-start" title="Pengirim belum terverifikasi: bisa jadi bukan kandidat. Agent tidak menanggapinya.">
              Belum terverifikasi<span className="sr-only">: bisa jadi bukan kandidat. Agent tidak menanggapinya.</span>
            </span>
          )}
          {m.subject && <p className="text-xs font-semibold break-words">{m.subject}</p>}
          <p className="whitespace-pre-line break-words">{m.body}</p>
        </li>
      ))}
    </ol>
  );
}
