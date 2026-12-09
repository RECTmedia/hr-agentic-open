import Link from "next/link";
import type { ReactNode } from "react";
import { API } from "./types";

/** "PT Sinar Logistik Nusantara" → "SLN": the tile shown when HR has not uploaded a logo. */
function initials(company: string) {
  return company.split(/\s+/).filter((w) => w && !/^(pt|cv|tbk)\.?$/i.test(w)).slice(0, 3).map((w) => w[0]).join("").toUpperCase();
}

/** One logo tile style for every public page, then "Karier di {company}" (a back link on a job page). */
export function Brand({ company, logo, back = false }: { company: string | null; logo: string | null; back?: boolean }) {
  const label = company ? `Karier di ${company}` : back ? "Semua lowongan" : "Karier";
  const tile = "size-12 shrink-0 rounded-lg border border-[color:var(--line)]";
  return (
    <div className="flex items-center gap-3 min-w-0">
      {logo ? (
        // eslint-disable-next-line @next/next/no-img-element -- a small logo from the API: next/image can't optimise it
        <img src={`${API}${logo}`} alt={company ? `Logo ${company}` : "Logo perusahaan"} className={`${tile} bg-[color:var(--card)] object-contain p-1`} />
      ) : company && (
        <span aria-hidden="true" className={`${tile} bg-[color:var(--teal)] text-[color:var(--teal-ink)] font-bold text-sm flex items-center justify-center`}>{initials(company)}</span>
      )}
      {back ? (
        <Link href="/karir" className="min-h-11 inline-flex items-center gap-1 text-sm font-semibold text-teal hover:underline min-w-0">
          <span className="ms sm" aria-hidden="true">arrow_back</span><span className="break-words">{label}</span>
        </Link>
      ) : (
        <p className="text-lg font-semibold break-words">{label}</p>
      )}
    </div>
  );
}

/** A job fact with its icon: location, pay, working hours. */
export function Fact({ icon, children }: { icon: string; children: ReactNode }) {
  return (
    <li className="flex items-start gap-2.5">
      <span className="ms text-teal mt-0.5" aria-hidden="true">{icon}</span>
      <span className="min-w-0 break-words">{children}</span>
    </li>
  );
}

const STEPS = ["CV dibaca dengan bantuan AI", "Ditinjau tim HR", "Dihubungi lewat WhatsApp atau email"];

/** What happens after applying. `plain` drops the heading, for use inside a result panel; `row` lays steps out across on wide screens;
 *  `active` marks step 1 as under way (only once the application is sent). */
export function NextSteps({ plain = false, row = false, active = false }: { plain?: boolean; row?: boolean; active?: boolean }) {
  const list = (
    <ol className={`flex flex-col gap-2 ${row ? "md:flex-row md:gap-6" : ""}`}>
      {STEPS.map((s, i) => {
        const now = active && i === 0;
        return (
          <li key={s} className="flex items-start gap-2.5" aria-current={now ? "step" : undefined}>
            <span className={`size-6 shrink-0 rounded-full border text-xs font-semibold flex items-center justify-center num ${now ? "border-[color:var(--teal)] bg-[color:var(--teal)] text-[color:var(--teal-ink)]" : "border-[color:var(--line)] bg-[color:var(--card)]"}`} aria-hidden="true">{i + 1}</span>
            <span className="flex flex-col items-start gap-1.5">
              <span className={now ? "text-teal font-semibold" : "muted"}>{s}</span>
              {now && <span className="chip chip-teal">Sedang berjalan</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
  if (plain) return <div className="sunk border border-[color:var(--line)] p-4 text-left">{list}</div>;
  return (
    <section className="sunk border border-[color:var(--line)] p-5 flex flex-col gap-3" aria-labelledby="next-steps">
      <h2 id="next-steps" className="text-lg font-semibold flex items-center gap-2"><span className="ms text-teal" aria-hidden="true">info</span>Proses selanjutnya</h2>
      {list}
    </section>
  );
}

/** A result that replaces a form: icon tile, title (focused so it is read out), text, then an optional action. */
export function Result({ icon, title, body, tone = "teal", children }: { icon: string; title: string; body: string; tone?: "teal" | "clay" | "neutral"; children?: ReactNode }) {
  return (
    <section className="card p-6 flex flex-col items-center text-center gap-3" aria-labelledby="msg">
      <span className={`size-14 rounded-lg flex items-center justify-center ${{ teal: "bg-teal-tint text-teal", clay: "bg-clay-tint text-clay", neutral: "sunk muted" }[tone]}`} aria-hidden="true">
        <span className="ms" style={{ fontSize: 28 }}>{icon}</span>
      </span>
      <h2 id="msg" className="text-lg font-bold" tabIndex={-1}>{title}</h2>
      <p className="muted leading-relaxed">{body}</p>
      {children}
    </section>
  );
}
