"use client";

import { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { activeChat, AGENT_DOCKED, CHAT_ACTIVE, CHATS_CHANGED, NEW_AGENT_CHAT } from "@/components/assistant/chat-panel";
import { apiMessage } from "@/lib/api";
import { deleteSession, listSessions } from "@/lib/chat";
import { ago } from "@/lib/time";
import { useRealtime } from "@/lib/realtime";
import { createBrowserClient } from "@/lib/supabase/client";

type Section = "agent" | "home" | "jobs" | "agents" | "reports" | "settings";
export type SidebarJob = { id: string; title: string; status: string };

const NAV: { id: Section; label: string; icon: string; href: string }[] = [
  { id: "agent", label: "Agent HR", icon: "auto_awesome", href: "/" },
  { id: "home", label: "Beranda", icon: "home", href: "/beranda" },
  { id: "jobs", label: "Lowongan", icon: "work", href: "/jobs" },
  { id: "agents", label: "Tim Agent", icon: "groups", href: "/agents" },
  { id: "reports", label: "Laporan", icon: "bar_chart", href: "/reports" },
];

function sectionOf(path: string): Section {
  if (path === "/") return "agent";
  if (path.startsWith("/jobs") || path.startsWith("/applications")) return "jobs";
  if (path.startsWith("/agents")) return "agents";
  if (path.startsWith("/reports")) return "reports";
  if (path.startsWith("/settings")) return "settings";
  return "home"; // /beranda, /pesan-belum-dikenali
}

function toggleTheme() {
  const dark = document.documentElement.classList.toggle("dark");
  try {
    localStorage.setItem("theme", dark ? "dark" : "light");
  } catch {
    // Storage blocked: the toggle still works for this page view.
  }
}

async function signOut() {
  // Local scope drops this device's session before the revoke request, so a network error can't keep HR signed in.
  await createBrowserClient().auth.signOut({ scope: "local" });
  // A full page load clears every page Next kept in memory, so nothing from this session comes back.
  window.location.replace("/login");
}

const railItem = "w-16 flex flex-col items-center gap-0.5 rounded-lg py-2 text-[12px] font-medium leading-tight text-center";
const railOn = "bg-teal-tint text-teal font-semibold";
const railOff = "muted hover:bg-[var(--sunk)] hover:text-[color:var(--ink)]";
const panelItem = "flex items-center gap-2 min-h-10 rounded-lg px-2.5 py-1.5 text-[15px] min-w-0";
const panelOn = "bg-teal-tint text-teal font-semibold";
const panelOff = "hover:bg-[var(--sunk)]";

function PanelLink({ href, on, icon, children, onClick }: { href: string; on: boolean; icon?: string; children: React.ReactNode; onClick?: () => void }) {
  return (
    <Link href={href} onClick={onClick} aria-current={on ? "page" : undefined} className={`${panelItem} ${on ? panelOn : panelOff}`}>
      {icon && <span className="ms" aria-hidden="true">{icon}</span>}
      <span className="truncate">{children}</span>
    </Link>
  );
}

function JobList({ jobs, href, current, label }: { jobs: SidebarJob[]; href: (id: string) => string; current: (id: string) => boolean; label: string }) {
  return (
    <section className="flex flex-col gap-1" aria-label={label}>
      <h3 className="px-2.5 pt-3 text-xs font-semibold uppercase tracking-wide muted">{label}</h3>
      {jobs.length === 0 ? (
        <p className="px-2.5 text-sm muted">Belum ada lowongan.</p>
      ) : (
        <ul className="flex flex-col gap-0.5">
          {jobs.map((j) => (
            <li key={j.id}>
              <PanelLink href={href(j.id)} on={current(j.id)}>
                {j.title}
                {j.status === "draft" && <span className="muted font-normal"> · Draf</span>}
              </PanelLink>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RecentChats() {
  const [chats, setChats] = useState<{ id: string; title: string; updated_at: string }[] | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [failed, setFailed] = useState(false);
  const [current, setCurrent] = useState<string | null>(() => activeChat.id); // the chat open in Agent HR, on any page
  useEffect(() => {
    const active = (e: Event) => setCurrent((e as CustomEvent<string | null>).detail);
    window.addEventListener(CHAT_ACTIVE, active);
    return () => window.removeEventListener(CHAT_ACTIVE, active);
  }, []);
  useEffect(() => {
    let live = true;
    const load = () =>
      listSessions().then(
        (c) => live && (setChats(c), setFailed(false)),
        () => live && setFailed(true),
      );
    load();
    window.addEventListener(CHATS_CHANGED, load);  // this tab sent a message
    return () => {
      live = false;
      window.removeEventListener(CHATS_CHANGED, load);
    };
  }, []);
  useRealtime([{ table: "chat_sessions" }], () => window.dispatchEvent(new Event(CHATS_CHANGED))); // another tab or device
  const label = (c: { title: string }) => (c.title.startsWith("Attached:") ? "Lampiran CV" : c.title);

  async function remove(c: { id: string; title: string }) {
    if (!window.confirm(`Hapus chat "${label(c)}"? Pesannya dan kartu yang belum dijalankan ikut terhapus. Tidak bisa dikembalikan.`)) return;
    try {
      await deleteSession(c.id);
    } catch (e) {
      window.alert(apiMessage(e));
      return;
    }
    setChats((cs) => cs && cs.filter((x) => x.id !== c.id));
    heading.current?.focus(); // the pressed button went with its row
    if (c.id === current) {
      // the open chat is gone: Agent HR starts an empty one, and "/" no longer names the deleted chat
      if (window.location.pathname === "/") window.history.replaceState(null, "", "/");
      window.dispatchEvent(new Event(NEW_AGENT_CHAT));
    }
  }

  return (
    <section className="flex flex-col gap-1" aria-label="Chat terakhir">
      <h3 ref={heading} tabIndex={-1} className="px-2.5 pt-3 text-xs font-semibold uppercase tracking-wide muted">Chat terakhir</h3>
      {failed ? (
        <p className="px-2.5 text-sm muted">Chat terakhir tidak bisa dimuat.</p>
      ) : chats === null ? (
        <p className="px-2.5 text-sm muted">Memuat…</p>
      ) : chats.length === 0 ? (
        <p className="px-2.5 text-sm muted">Belum ada chat.</p>
      ) : (
        <ul className="flex flex-col gap-0.5">
          {chats.map((c) => {
            const on = current === c.id;
            return (
              <li key={c.id} className="relative">
                <Link
                  href={`/?chat=${c.id}`}
                  aria-current={on ? "page" : undefined}
                  className={`flex flex-col min-w-0 rounded-lg py-1.5 pl-2.5 pr-10 ${on ? panelOn : panelOff}`}
                >
                  <span className="truncate text-[15px]">{label(c)}</span>
                  <span className={`text-xs font-normal ${on ? "" : "muted"}`}>{ago(c.updated_at)}</span>
                </Link>
                <button
                  type="button"
                  className="btn btn-text neutral absolute right-1 top-1/2 -translate-y-1/2 w-8 h-8"
                  style={{ padding: 0, minHeight: 0 }}
                  aria-label={`Hapus chat: ${label(c)}`}
                  title="Hapus chat"
                  onClick={() => remove(c)}
                >
                  <span className="ms sm" aria-hidden="true">delete</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

// The items of the current section; null when the section has none.
function Panel({ section, user, jobs }: { section: Section; user: "HR" | "CEO"; jobs: SidebarJob[] }) {
  const path = usePathname();
  const job = useSearchParams().get("job");
  if (section === "agent") {
    return (
      <>
        <PanelLink href="/" on={false} icon="add_comment" onClick={() => window.dispatchEvent(new Event(NEW_AGENT_CHAT))}>
          Chat baru
        </PanelLink>
        <RecentChats />
        <JobList jobs={jobs} label="Tanya per lowongan" href={(id) => `/?job=${id}`} current={(id) => job === id} />
      </>
    );
  }
  if (section === "home") {
    return (
      <>
        <PanelLink href="/beranda" on={path === "/beranda"} icon="dashboard">Ringkasan hari ini</PanelLink>
        <PanelLink href="/pesan-belum-dikenali" on={path === "/pesan-belum-dikenali"} icon="mark_unread_chat_alt">Pesan belum dikenali</PanelLink>
      </>
    );
  }
  if (section === "jobs") {
    return (
      <>
        <PanelLink href="/jobs" on={path === "/jobs"} icon="list">Semua lowongan</PanelLink>
        {user === "HR" && <PanelLink href="/jobs/new" on={path === "/jobs/new"} icon="add">Lowongan baru</PanelLink>}
        <JobList jobs={jobs} label="Lowongan" href={(id) => `/jobs/${id}`} current={(id) => path === `/jobs/${id}`} />
      </>
    );
  }
  return null;
}

const PANEL_TITLE: Partial<Record<Section, string>> = { agent: "Agent HR", home: "Beranda", jobs: "Lowongan" };

// Rail plus the section panel. Rendered twice (desktop aside, mobile sheet), so ids come from useId.
function Nav({ user, jobs, panelOpen, setPanelOpen }: { user: "HR" | "CEO"; jobs: SidebarJob[]; panelOpen: boolean; setPanelOpen?: (v: boolean) => void }) {
  const section = sectionOf(usePathname());
  const panelId = useId();
  const title = PANEL_TITLE[section];
  const showPanel = !!title && panelOpen;
  const rail = (s: { id: Section; label: string; icon: string; href: string }) => {
    const on = s.id === section;
    return (
      <Link key={s.id} href={s.href} aria-current={on ? "page" : undefined} className={`${railItem} ${on ? railOn : railOff}`}>
        <span className={`ms ${on ? "fill" : ""}`} aria-hidden="true" style={{ fontSize: 22 }}>{s.icon}</span>
        {s.label}
      </Link>
    );
  };

  return (
    <div className="flex h-full min-h-0">
      <div className="w-[76px] shrink-0 flex flex-col items-center gap-1 py-3 border-r rule" style={{ background: "var(--card)" }}>
        <Link href="/" className="w-9 h-9 mb-1 rounded-lg grid place-items-center" style={{ background: "var(--teal)", color: "var(--teal-ink)" }} aria-label="Rekrutmen HR, ke Agent HR">
          <span className="ms" aria-hidden="true">description</span>
        </Link>
        {title && setPanelOpen && (
          <button
            type="button"
            className="btn btn-text neutral w-10 h-10"
            style={{ padding: 0 }}
            aria-expanded={panelOpen}
            aria-controls={panelOpen ? panelId : undefined}
            aria-label={panelOpen ? `Sembunyikan panel ${title}` : `Tampilkan panel ${title}`}
            title={panelOpen ? "Sembunyikan panel" : "Tampilkan panel"}
            onClick={() => setPanelOpen(!panelOpen)}
          >
            <span className="ms" aria-hidden="true">{panelOpen ? "left_panel_close" : "left_panel_open"}</span>
          </button>
        )}
        <nav aria-label="Menu utama" className="flex flex-col items-center gap-1 mt-1">
          {NAV.map(rail)}
        </nav>
        <div className="mt-auto flex flex-col items-center gap-1">
          {rail({ id: "settings", label: "Pengaturan", icon: "settings", href: "/settings" })}
          <button type="button" onClick={toggleTheme} className="btn btn-text neutral w-10 h-10" style={{ padding: 0 }} aria-label="Ganti tema terang atau gelap" title="Ganti tema">
            <span className="dark:hidden"><span className="ms" aria-hidden="true">dark_mode</span></span>
            <span className="hidden dark:inline"><span className="ms" aria-hidden="true">light_mode</span></span>
          </button>
          <span className="w-9 h-9 rounded-lg border rule grid place-items-center text-xs font-bold bg-teal-tint text-teal" role="img" aria-label={`Masuk sebagai ${user}`} title={`Masuk sebagai ${user}`}>
            {user}
          </span>
          <button type="button" onClick={signOut} className="btn btn-text neutral w-10 h-10" style={{ padding: 0 }} aria-label="Keluar" title="Keluar">
            <span className="ms" aria-hidden="true">logout</span>
          </button>
        </div>
      </div>
      {showPanel && (
        <div id={panelId} className="w-[min(16rem,calc(100vw-8rem))] shrink-0 flex flex-col min-h-0 border-r rule" style={{ background: "var(--card)" }}>
          <h2 className="px-5 pt-5 pb-2 text-lg font-bold">{title}</h2>
          <div className="flex-1 min-h-0 overflow-y-auto px-2.5 pb-4 flex flex-col gap-0.5">
            <Panel section={section} user={user} jobs={jobs} />
          </div>
        </div>
      )}
    </div>
  );
}

export function Sidebar({ user, jobs }: { user: "HR" | "CEO"; jobs: SidebarJob[] }) {
  const [panelOpen, setPanelOpen] = useState(true);
  const [menuOpen, setMenuOpen] = useState(false);
  // Agent HR docked beside the page takes the panel's room; the panel comes back when the chat closes.
  useEffect(() => {
    const dock = (e: Event) => setPanelOpen(!(e as CustomEvent<boolean>).detail);
    window.addEventListener(AGENT_DOCKED, dock);
    return () => window.removeEventListener(AGENT_DOCKED, dock);
  }, []);
  const section = sectionOf(usePathname());
  const here = section === "settings" ? "Pengaturan" : NAV.find((n) => n.id === section)?.label;

  return (
    <>
      <aside aria-label="Navigasi" className="hidden lg:block sticky top-0 h-dvh shrink-0">
        <Nav user={user} jobs={jobs} panelOpen={panelOpen} setPanelOpen={setPanelOpen} />
      </aside>

      {/* Below lg the sidebar folds into a menu button; the sheet holds the same rail and panel. */}
      <header className="lg:hidden sticky top-0 z-40 h-14 px-2 flex items-center gap-2 border-b rule" style={{ background: "var(--paper)" }}>
        <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
          <SheetTrigger render={<button type="button" className="btn btn-text neutral min-w-11 min-h-11" style={{ padding: 0 }} aria-label="Buka menu" />}>
            <span className="ms" aria-hidden="true">menu</span>
          </SheetTrigger>
          <SheetContent side="left" showCloseButton={false} className="gap-0 p-0 data-[side=left]:w-auto data-[side=left]:max-w-[calc(100vw-3rem)]">
            <SheetTitle className="sr-only">Menu</SheetTitle>
            {/* Any link click closes the menu; the page behind it changes. */}
            <div className="h-full" onClick={(e) => (e.target as HTMLElement).closest("a") && setMenuOpen(false)}>
              <Nav user={user} jobs={jobs} panelOpen />
            </div>
          </SheetContent>
        </Sheet>
        <span className="font-bold tracking-tight">Rekrutmen HR</span>
        {here && <span className="muted truncate">· {here}</span>}
      </header>
    </>
  );
}

// The page beside the chat; on "/" the chat is the page, so this area is empty and hidden. relative: a visually
// hidden checkbox (sr-only, absolute) stays inside this scrolling pane instead of stretching the window.
export function PageArea({ children }: { children: React.ReactNode }) {
  return (
    <div className={usePathname() === "/" ? "hidden" : "relative flex-1 min-w-0 flex flex-col lg:overflow-y-auto lg:overscroll-contain"}>
      {children}
    </div>
  );
}
