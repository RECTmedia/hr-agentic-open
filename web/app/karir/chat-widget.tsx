"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { API } from "./types";

// The /karir chat: a candidate logs in with an emailed code (or a password set after one) and talks to the
// recruitment agent, like on WhatsApp. The session token lives in localStorage; the API owns these accounts.
const KEY = "karir_token";
const POLL_MS = 3000;
// shortcut: the agent stays silent on purpose at times (HR holds the conversation, after STOP), and nothing tells
// the page; the typing bubble gives up after a minute. Upgrade: have the API report when an answer is under way.
const TYPING_MS = 60_000;
const MAX_BYTES = 10 * 1024 * 1024;
const CV_TYPES = ["application/pdf", "image/png", "image/jpeg", "image/webp"];

type Msg = { id: number; direction: "in" | "out"; body: string; at: string; hr: boolean };
type Step = "email" | "code" | "password" | "chat";

async function call<T>(path: string, init: RequestInit = {}, token?: string | null): Promise<T> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, { ...init, headers });
  } catch {
    throw Object.assign(new Error("Tidak bisa terhubung ke server. Periksa koneksi Anda lalu coba lagi."), { status: 0 });
  }
  if (!res.ok) {
    let message = `Terjadi kesalahan. Coba lagi. (kode ${res.status})`;
    try {
      const detail = (await res.json()).detail;
      if (typeof detail === "string") message = detail;
      else if (Array.isArray(detail) && detail[0]?.msg) message = String(detail[0].msg).replace(/^Value error, /, "");
    } catch { /* not JSON: keep the generic sentence */ }
    throw Object.assign(new Error(message), { status: res.status });
  }
  return res.json() as Promise<T>;
}

// http(s) addresses only (never javascript:), without the sentence's closing punctuation: "isi form https://x/y ."
const URL_RE = /(https?:\/\/[^\s<>"]*[^\s<>".,;:!?)\]])/g;

/** The text with its web addresses as links; split() puts each captured URL at an odd index. */
function linked(text: string) {
  return text.split(URL_RE).map((part, i) =>
    i % 2 ? <a key={i} href={part} target="_blank" rel="noopener noreferrer" className="underline text-teal break-all">{part}</a> : part);
}

const time = (at: string) => new Date(at).toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });

export function ChatWidget() {
  const [open, setOpen] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [step, setStep] = useState<Step>("email");
  const [email, setEmail] = useState("");
  const [secret, setSecret] = useState("");
  const [text, setText] = useState("");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [settingPw, setSettingPw] = useState(false);
  const [notice, setNotice] = useState("");
  const [typing, setTyping] = useState(false);  // sent, the agent's answer not in yet
  const list = useRef<HTMLDivElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const lastId = useRef(0);

  const signOut = useCallback(() => {
    localStorage.removeItem(KEY);
    setToken(null); setStep("email"); setMsgs([]); setSecret(""); setSettingPw(false); setNotice(""); setTyping(false); lastId.current = 0;
  }, []);

  const poll = useCallback(async () => {
    if (!token) return;
    try {
      const res = await call<{ email: string; messages: Msg[] }>(`/karir/chat?after=${lastId.current}`, {}, token);
      setEmail(res.email);
      if (res.messages.length) {
        lastId.current = res.messages[res.messages.length - 1].id;
        // a manual poll after sending can overlap the timer's: keep each message once
        setMsgs((m) => { const last = m.at(-1)?.id ?? 0; return [...m, ...res.messages.filter((x) => x.id > last)]; });
        if (res.messages.some((x) => x.direction === "out")) setTyping(false);
      }
    } catch (e) {
      if ((e as { status?: number }).status === 401) signOut();
    }
  }, [token, signOut]);

  useEffect(() => {
    if (!open || !token) return;
    poll();
    const t = setInterval(poll, POLL_MS);
    return () => clearInterval(t);
  }, [open, token, poll]);

  useEffect(() => { list.current?.scrollTo({ top: list.current.scrollHeight }); }, [msgs, typing]);

  useEffect(() => {
    // full screen below the sm breakpoint: the page behind must not scroll along with the chat
    if (!open || !window.matchMedia("(max-width: 639px)").matches) return;
    const html = document.documentElement, before = html.style.overflow;
    html.style.overflow = "hidden";
    return () => { html.style.overflow = before; };
  }, [open]);

  useEffect(() => {
    if (!typing) return;
    const t = setTimeout(() => setTyping(false), TYPING_MS);
    return () => clearTimeout(t);
  }, [typing]);

  async function run(fn: () => Promise<void>) {
    setBusy(true); setError("");
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  const sendCode = () => run(async () => {
    await call("/karir/auth/code", { method: "POST", body: JSON.stringify({ email }) });
    setSecret(""); setStep("code");
  });

  const logIn = (kind: "code" | "password") => run(async () => {
    const res = await call<{ token: string; email: string }>("/karir/auth/login",
      { method: "POST", body: JSON.stringify({ email, [kind]: secret }) });
    localStorage.setItem(KEY, res.token);
    setEmail(res.email); setSecret(""); setMsgs([]); lastId.current = 0; setToken(res.token); setStep("chat");
  });

  const logOut = () => run(async () => {
    await call("/karir/auth/logout", { method: "POST" }, token).catch(() => undefined);
    signOut();
  });

  const sending = useRef(false);  // state lags a fast second Enter; a ref doesn't
  const send = () => {
    if (sending.current || !text.trim()) return;
    sending.current = true;
    return run(async () => {
      try { await post(text.trim()); } finally { sending.current = false; }
    });
  };
  const post = async (body: string) => {
    await call("/karir/chat", { method: "POST", body: JSON.stringify({ text: body }) }, token);
    setText(""); setTyping(true); await poll();
  };

  const sendCv = (f: File) => run(async () => {
    if (!CV_TYPES.includes(f.type)) throw new Error("CV harus berupa PDF atau foto (JPG, PNG, WEBP).");
    if (f.size > MAX_BYTES) throw new Error("Ukuran CV lebih dari 10 MB. Kecilkan file atau unggah PDF.");
    const form = new FormData();
    form.append("file", f);
    await call("/karir/chat/cv", { method: "POST", body: form }, token);
    setTyping(true); await poll();
  });

  const savePassword = () => run(async () => {
    await call("/karir/auth/password", { method: "POST", body: JSON.stringify({ password: secret }) }, token);
    setSecret(""); setSettingPw(false); setNotice("Kata sandi tersimpan. Lain kali Anda bisa masuk dengan kata sandi ini.");
  });

  if (!open) {
    return (
      <button type="button" aria-label="Chat dengan kami" onClick={() => {
        const saved = token ?? localStorage.getItem(KEY);  // a session from an earlier visit
        if (saved && !token) { setToken(saved); setStep("chat"); }
        setOpen(true);
      }}
        className="fixed bottom-5 right-5 z-50 size-14 rounded-full bg-[color:var(--teal)] text-[color:var(--teal-ink)] shadow-lg flex items-center justify-center hover:bg-[color:var(--teal-hover)]">
        <span className="ms" style={{ fontSize: 28 }} aria-hidden="true">chat</span>
      </button>
    );
  }

  const input = "field";
  return (
    <section aria-label="Chat rekrutmen"
      className="fixed z-50 inset-x-0 top-0 h-dvh sm:inset-auto sm:bottom-5 sm:right-5 sm:w-[380px] sm:h-[560px] sm:max-h-[calc(100dvh-40px)] card shadow-xl flex flex-col overflow-hidden overscroll-contain">
      <header className="flex items-center gap-2 px-4 py-3 bg-[color:var(--teal)] text-[color:var(--teal-ink)]">
        <span className="ms" aria-hidden="true">support_agent</span>
        <div className="flex-1 min-w-0">
          <p className="font-semibold leading-tight">Asisten Rekrutmen</p>
          {step === "chat" && email && <p className="text-xs opacity-90 truncate">{email}</p>}
        </div>
        {step === "chat" && (
          <button type="button" onClick={logOut} className="text-sm font-semibold px-2 min-h-11 hover:underline">Keluar</button>
        )}
        <button type="button" onClick={() => setOpen(false)} aria-label="Tutup chat" className="min-h-11 min-w-11 flex items-center justify-center">
          <span className="ms" aria-hidden="true">close</span>
        </button>
      </header>

      {step !== "chat" ? (
        <form className="flex-1 overflow-y-auto p-5 flex flex-col gap-4"
          onSubmit={(e) => { e.preventDefault(); if (step === "email") sendCode(); else logIn(step === "code" ? "code" : "password"); }}>
          <p className="muted text-sm leading-relaxed">
            {step === "code" ? `Kami mengirim 6 digit kode ke ${email}. Kode berlaku 10 menit.`
              : "Masuk untuk bertanya soal lowongan, melamar dengan CV, dan mengikuti proses lamaran Anda."}
          </p>
          {step !== "code" && (
            <label className="flex flex-col gap-1.5 text-sm font-semibold">Email
              <input className={input} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </label>
          )}
          {step === "code" && (
            <label className="flex flex-col gap-1.5 text-sm font-semibold">Kode masuk
              <input className={`${input} num tracking-widest`} inputMode="numeric" autoComplete="one-time-code" pattern="\d{6}" maxLength={6} required
                value={secret} onChange={(e) => setSecret(e.target.value.replace(/\D/g, ""))} autoFocus />
            </label>
          )}
          {step === "password" && (
            <label className="flex flex-col gap-1.5 text-sm font-semibold">Kata sandi
              <input className={input} type="password" autoComplete="current-password" required value={secret} onChange={(e) => setSecret(e.target.value)} />
            </label>
          )}
          {error && <p className="text-sm text-clay" role="alert">{error}</p>}
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Memproses…" : step === "email" ? "Kirim kode ke email" : "Masuk"}
          </button>
          {step === "email" && <button type="button" className="btn btn-text" onClick={() => { setError(""); setSecret(""); setStep("password"); }}>Masuk dengan kata sandi</button>}
          {step === "password" && <button type="button" className="btn btn-text" onClick={() => { setError(""); setStep("email"); }}>Masuk dengan kode email</button>}
          {step === "code" && <button type="button" className="btn btn-text" onClick={() => { setError(""); setStep("email"); }}>Ganti email atau kirim ulang kode</button>}
        </form>
      ) : (
        <>
          <div ref={list} className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-3 py-4 flex flex-col gap-2 bg-[color:var(--sunk)]" aria-live="polite">
            {msgs.length === 0 && (
              <p className="text-sm muted text-center px-4 py-6">Halo! Tanyakan lowongan yang dibuka, atau kirim CV Anda lewat tombol klip untuk melamar.</p>
            )}
            {msgs.map((m) => (
              <div key={m.id} className={`max-w-[85%] rounded-lg px-3 py-2 text-sm leading-relaxed whitespace-pre-wrap break-words shadow-sm ${
                m.direction === "in" ? "self-end bg-[color:var(--teal-tint)]" : "self-start bg-[color:var(--card)]"}`}>
                {m.hr && m.direction === "out" && <p className="text-xs font-semibold text-teal mb-0.5">Tim HR</p>}
                {linked(m.body)}
                <span className="block text-right text-[11px] muted mt-0.5 num">{time(m.at)}</span>
              </div>
            ))}
            {typing && (
              <div role="status" className="self-start bg-[color:var(--card)] rounded-lg px-3 py-2.5 shadow-sm flex items-center gap-2">
                <span className="flex gap-1" aria-hidden="true">
                  {[0, 150, 300].map((d) => (
                    <span key={d} className="size-1.5 rounded-full bg-[color:var(--ink-2)] motion-safe:animate-bounce" style={{ animationDelay: `${d}ms` }} />
                  ))}
                </span>
                <span className="text-xs muted">Asisten sedang mengetik…</span>
              </div>
            )}
          </div>
          {notice && <p className="text-xs px-4 pt-2 text-teal" role="status">{notice}</p>}
          {error && <p className="text-xs px-4 pt-2 text-clay" role="alert">{error}</p>}
          {settingPw ? (
            <form key="password" className="flex gap-2 p-3 border-t border-[color:var(--line)]" onSubmit={(e) => { e.preventDefault(); savePassword(); }}>
              <input className={`${input} flex-1`} type="password" autoComplete="new-password" minLength={8} required placeholder="Kata sandi baru (min. 8 karakter)"
                aria-label="Kata sandi baru" autoFocus value={secret} onChange={(e) => setSecret(e.target.value)} />
              <button type="submit" className="btn btn-primary" disabled={busy}>Simpan</button>
              <button type="button" className="btn btn-text" onClick={() => { setSettingPw(false); setSecret(""); }}>Batal</button>
            </form>
          ) : (
            <form key="message" className="flex items-end gap-2 p-3 border-t border-[color:var(--line)]" onSubmit={(e) => { e.preventDefault(); send(); }}>
              <input ref={file} type="file" accept={CV_TYPES.join(",")} className="sr-only" tabIndex={-1}
                onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) sendCv(f); }} />
              <button type="button" onClick={() => file.current?.click()} aria-label="Kirim CV" disabled={busy}
                className="min-h-11 min-w-11 flex items-center justify-center muted hover:text-teal">
                <span className="ms" aria-hidden="true">attach_file</span>
              </button>
              <textarea className={`${input} flex-1 resize-none`} rows={1} maxLength={2000} placeholder="Tulis pesan" aria-label="Pesan"
                value={text} onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
              <button type="submit" aria-label="Kirim" disabled={busy || !text.trim()}
                className="min-h-11 min-w-11 rounded-full bg-[color:var(--teal)] text-[color:var(--teal-ink)] flex items-center justify-center disabled:opacity-50">
                <span className="ms" aria-hidden="true">send</span>
              </button>
            </form>
          )}
          {!settingPw && (
            <button type="button" className="btn btn-text self-center mb-1" onClick={() => { setNotice(""); setError(""); setSecret(""); setSettingPw(true); }}>
              Atur kata sandi
            </button>
          )}
        </>
      )}
    </section>
  );
}
