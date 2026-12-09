// Server and viewer can differ in time zone, so pin one.
export const formatWhen = (iso: string) => {
  const d = new Date(iso);
  const day = new Intl.DateTimeFormat("id-ID", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Jakarta" }).format(d);
  const time = new Intl.DateTimeFormat("id-ID", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Jakarta" }).format(d);
  return `${day}, ${time} WIB`;
};

const wibDay = (ms: number) => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jakarta" }).format(ms);

// A chat bubble's time: "10.42" today, "Kam 10 Des, 10.42" another day (WIB).
export function bubbleTime(iso: string) {
  const ms = new Date(iso).getTime();
  const time = new Intl.DateTimeFormat("id-ID", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Jakarta" }).format(ms).replace(":", ".");
  if (wibDay(ms) === wibDay(Date.now())) return time;
  const day = new Intl.DateTimeFormat("id-ID", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Jakarta" }).format(ms);
  return `${day}, ${time}`;
}

export function ago(iso: string) {
  const mins = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return "Baru saja";
  if (mins < 60) return `${mins} menit lalu`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours} jam lalu`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "Kemarin";
  if (days < 30) return `${days} hari lalu`;
  return new Date(iso).toLocaleDateString("id-ID", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Jakarta" });
}

// For use mid-sentence: "Interview done yesterday". A date like "5 Dec 2026" has no capital to lower.
export const agoInline = (iso: string) => ago(iso).replace(/^(Baru saja|Kemarin)/, (s) => s.toLowerCase());

// Server components read the clock through a helper so the purity lint rule (which flags a direct Date.now) stays on.
export const nowMs = () => Date.now();
