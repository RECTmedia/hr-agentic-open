"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { salaryRange } from "@/lib/money";
import { Brand, Fact, NextSteps, Result } from "./parts";
import { API, type PublicJob } from "./types";

type State = { phase: "loading" } | { phase: "error" } | { phase: "ok"; company: string | null; logo: string | null; jobs: PublicJob[] };

export function JobList() {
  const [state, setState] = useState<State>({ phase: "loading" });

  useEffect(() => {
    let live = true;
    fetch(`${API}/public/jobs`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((d) => live && setState({ phase: "ok", company: d.company, logo: d.logo, jobs: d.jobs }))
      .catch(() => live && setState({ phase: "error" }));
    return () => { live = false; };
  }, []);

  const company = state.phase === "ok" ? state.company : null;
  const count = state.phase === "ok" ? state.jobs.length : 0;
  return (
    <main className="w-full max-w-5xl mx-auto px-4 py-6 sm:py-10 flex flex-col gap-6">
      <header className="flex flex-col gap-5">
        <div className="pb-4 sm:border-b sm:border-[color:var(--line)]">
          <Brand company={company} logo={state.phase === "ok" ? state.logo : null} />
        </div>
        <div className="flex flex-col gap-1.5">
          <h1 className="text-2xl font-bold tracking-tight flex flex-wrap items-center gap-x-3 gap-y-1">
            Lowongan yang sedang dibuka
            {count > 0 && <span className="chip chip-teal chip-lg num" aria-label={`${count} lowongan`}>{count}</span>}
          </h1>
          <p className="muted leading-relaxed">Pilih lowongan, isi data Anda, dan unggah CV. Kami membalas lewat WhatsApp atau email.</p>
        </div>
      </header>
      {state.phase === "loading" && <p className="text-sm muted" role="status">Memuat lowongan…</p>}
      {state.phase === "error" && (
        <p className="text-sm text-clay" role="alert">Lowongan belum bisa dimuat. Periksa koneksi Anda lalu muat ulang halaman ini.</p>
      )}
      {state.phase === "ok" && state.jobs.length === 0 && (
        <Result icon="work_off" tone="neutral" title="Belum ada lowongan yang dibuka saat ini" body="Silakan kembali lagi nanti." />
      )}
      {state.phase === "ok" && state.jobs.length > 0 && (
        <>
          <ul className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {state.jobs.map((j) => {
              const pay = j.salary ? salaryRange(j.salary.min, j.salary.max) : null;
              return (
                <li key={j.id} className="card p-5 flex flex-col gap-4">
                  <h2 className="text-lg font-bold break-words">{j.title}</h2>
                  {(j.location || pay || j.work_schedule) && (
                    <ul className="flex flex-col gap-2 text-base">
                      {j.location && <Fact icon="location_on"><span className="sr-only">Lokasi: </span>{j.location}</Fact>}
                      {pay && <Fact icon="payments"><span className="sr-only">Gaji: </span><span className="num">{pay} per bulan</span></Fact>}
                      {j.work_schedule && <Fact icon="schedule"><span className="sr-only">Jadwal kerja: </span>{j.work_schedule}</Fact>}
                    </ul>
                  )}
                  <Link href={`/karir/${j.id}`} className="btn btn-primary w-full mt-auto" aria-label={`Lamar ${j.title}`}>Lamar</Link>
                </li>
              );
            })}
          </ul>
          <NextSteps row />
        </>
      )}
    </main>
  );
}
