import { Suspense } from "react";
import { redirect } from "next/navigation";
import { ReportButtons } from "@/components/report-buttons";
import { createClient } from "@/lib/supabase/server";
import { Help } from "@/components/help";

const ATTENTION_HELP = "Beranda menunjukkan apa yang perlu Anda kerjakan hari ini. Laporan ini rekap semua lowongan aktif untuk dibahas di rapat.";
// What the file holds (api/app/reports/render.py, kind "attention").
const ATTENTION_PARTS = [
  { icon: "stacked_bar_chart", label: "Ringkasan", text: "Jumlah kandidat per tahap di tiap lowongan" },
  { icon: "hourglass_top", label: "Tertahan", text: "Kandidat yang menunggu, dan sudah berapa hari" },
  { icon: "payments", label: "Biaya AI", text: "Biaya per lowongan dan per kandidat Siap wawancara" },
];

async function ReportsContent() {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  const jobsRes = await supabase.from("jobs").select("id, title").eq("status", "open").order("created_at", { ascending: false });
  if (jobsRes.error) throw new Error("Gagal memuat lowongan");
  const jobs = jobsRes.data;

  return (
    <>
      <main className="max-w-6xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-8">
        <header className="flex flex-col gap-1">
          <h1 className="text-2xl font-bold tracking-tight">Laporan</h1>
          <p className="muted">Unduh rekap rekrutmen untuk rapat. File dibuat saat Anda mengunduh, jadi angkanya selalu terbaru. Semua jam dalam WIB.</p>
        </header>

        <section aria-labelledby="attention" className="card p-4 sm:p-6 flex flex-col gap-4">
          <h2 id="attention" className="flex items-center gap-2 text-lg font-bold">
            Perlu perhatian<Help text={ATTENTION_HELP} />
          </h2>
          <ul className="grid sm:grid-cols-3 gap-3 text-sm">
            {ATTENTION_PARTS.map((x) => (
              <li key={x.label} className="sunk p-3 flex items-start gap-2">
                <span className="ms text-teal" aria-hidden="true">{x.icon}</span>
                <span><strong>{x.label}</strong><span className="muted block">{x.text}</span></span>
              </li>
            ))}
          </ul>
          <ReportButtons kind="attention" name="Perlu perhatian" />
        </section>

        <section aria-labelledby="finalists" className="flex flex-col gap-4">
          <div className="flex flex-col gap-1">
            <h2 id="finalists" className="text-lg font-bold">Perbandingan finalis</h2>
            <p className="text-sm muted">Satu file per lowongan: sampai 5 kandidat terkuat dengan skor, syarat yang terpenuhi, kekurangan, jadwal dan catatan wawancara, plus Saran AI. Butuh minimal 2 kandidat yang sudah Siap wawancara atau lebih lanjut.</p>
          </div>
          {jobs.length === 0 ? (
            <p className="card p-4 muted">Belum ada lowongan aktif.</p>
          ) : (
            <div className="card overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="sr-only">
                  <tr>
                    <th scope="col">Lowongan</th>
                    <th scope="col">Unduhan</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((j) => (
                    <tr key={j.id} className="border-t rule first:border-t-0">
                      <th scope="row" className="px-4 sm:px-6 py-4 text-left text-lg font-medium">{j.title}</th>
                      <td className="px-4 sm:px-6 py-4">
                        <div className="flex justify-end">
                          <ReportButtons kind="finalists" jobId={j.id} name={`Perbandingan finalis untuk ${j.title}`} />
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </main>
    </>
  );
}

// Cache Components needs the per-request session read inside a Suspense boundary.
export default function ReportsPage() {
  return (
    <Suspense>
      <ReportsContent />
    </Suspense>
  );
}
