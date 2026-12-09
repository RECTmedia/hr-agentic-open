import { Help } from "@/components/help";
// Controls who is contacted automatically, and who is approved without HR.
const HOW =
  "Rekomendasi kuat selalu dihubungi agent; Perlu dicek dihubungi bila lolos batas skor di Penilaian kandidat; Belum memenuhi " +
  "syarat wajib tidak pernah. Setelah kandidat menjawab: cocok 100% langsung disetujui dan diundang, yang lain dinilai Agent HR " +
  "dan disetujui bila masuk akal. Tidak berminat, minta bicara dengan HR, gaji di atas rentang, atau Agent ragu: menunggu " +
  "keputusan Anda. Undangan berisi slot wawancara yang Anda isi.";

// Decision 5 Dec 2026: every job follows up by itself; there is no switch and no Ketat/Longgar choice any more.
export function AutoAdvanceToggle() {
  return (
    <div className="flex flex-col gap-1">
      <p className="flex flex-wrap items-center gap-1.5 text-lg font-semibold">
        Kirim form otomatis
        <Help text={HOW} />
        <span className="chip chip-teal ml-auto">Aktif</span>
      </p>
      <p className="text-sm muted">Kandidat yang cocok disetujui dan diundang otomatis; yang perlu dipertimbangkan menunggu Anda.</p>
    </div>
  );
}
