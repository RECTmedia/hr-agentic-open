# Aplikasi Rekrutmen HR Agentic

Aplikasi rekrutmen HR berbasis agen AI untuk membantu seluruh alur rekrutmen: mulai dari screening CV, konfirmasi kandidat, penjadwalan wawancara, pembuatan bahan wawancara, hingga pelaporan harian.

## Gambaran Proyek

Proyek ini terdiri dari beberapa komponen yang saling terhubung:

```
            ┌──────────────┐        ┌──────────────────┐
  HR ─────▶ │  web/        │ ─────▶ │  api/            │ ──▶ Supabase (Postgres)
            │  Next.js     │        │  FastAPI+LangGraph│ ──▶ OpenRouter (LLM)
            └──────────────┘        └────────┬─────────┘ ──▶ Cal.com, Email, WhatsApp
                                             │
  Kandidat ─▶ /konfirmasi, /karir            ▼
                                     ┌──────────────────┐
  Latihan  ─▶ mcp-cv/ (CV fiktif) ─▶ │  Agen AI         │
                                     └──────────────────┘
```

### Fitur Utama

- **Screening CV & Checklist Terstruktur:** Membuat kriteria lowongan dan menilai CV secara konsisten menggunakan LLM melalui OpenRouter (model bawaan `openai/gpt-6-luna`) dengan pemisahan aspek pengalaman dan kompetensi.
- **Konfirmasi & Komunikasi Kandidat:** Form konfirmasi kandidat (`/konfirmasi/[token]`), halaman karir publik (`/karir`), serta integrasi balasan via Email (Resend / Cloudflare Email Worker) dan WhatsApp (OpenWA).
- **Penjadwalan Wawancara Otomatis:** Integrasi Cal.com untuk pemilihan jadwal wawancara beserta sinkronisasi webhook dan pembuatan bahan wawancara (*interview brief*).
- **Asisten AI & Kerja Pagi:** Chat asisten HR dengan akses *tool* untuk mengecek status pelamar, merangkum progres, membuat laporan PDF/Excel, dan menjalankan rutinitas pagi.
- **Portal CV Fiktif (MCP):** Server MCP (`mcp-cv/`) berisi 2.000 CV fiktif (Bahasa Indonesia dan Inggris) untuk latihan dan uji coba alur rekrutmen.

### Teknologi

| Lapisan | Teknologi |
|---|---|
| Backend | Python 3.12+, FastAPI, LangGraph, LangChain, Psycopg |
| Frontend | Node.js 22+, Next.js (App Router), Tailwind CSS, Supabase SSR, pnpm |
| Database & Auth | Supabase (lokal, cloud, atau self-hosted) |
| AI | OpenRouter (LLM), evaluasi kualitas screening di `eval/` |
| Infrastruktur | Docker / Podman Compose, Cloudflare Tunnel, Cloudflare Email Worker |

### Struktur Folder

| Folder / File | Keterangan |
|---|---|
| `api/` | Backend Python (**FastAPI**, **LangGraph**, **LangChain**, **Psycopg**) beserta unit test (`api/tests/`) dan skrip bantu (`api/scripts/`). |
| `web/` | Frontend **Next.js** (App Router, Tailwind CSS, Supabase SSR). |
| `mcp-cv/` | Server MCP standalone berisi 2.000 CV fiktif untuk uji coba pengambilan CV dari portal. |
| `supabase/` | Konfigurasi Supabase lokal dan seluruh migrasi SQL (`supabase/migrations/`). |
| `workshop-ai/` | Modul latihan arsitektur *Manager + 2 Worker* (LangGraph). |
| `deploy/` | Konfigurasi *self-hosted* lengkap (Docker/Podman Compose + Supabase self-hosted). |
| `cloudflare/` | Contoh Cloudflare Email Worker untuk meneruskan balasan email kandidat ke API. |
| `eval/` | Evaluasi kualitas screening CV (*screening quality gate*). |
| `docs/` | Seluruh panduan penggunaan, pengembangan lokal, dan penjadwalan tugas. |
| `docker-compose.yml` & `.env.example` | Konfigurasi siap pakai untuk menjalankan aplikasi versi online dengan Podman/Docker Compose + Cloudflare Tunnel. |

## Panduan Menjalankan

Pilih panduan sesuai kebutuhan Anda:

1. **Menjalankan Aplikasi Langsung (Versi Online — Disarankan):**
   [docs/panduan-online.md](docs/panduan-online.md) — Menjalankan aplikasi di laptop menggunakan container (Podman Compose) yang terhubung ke Supabase Cloud dan domain sendiri lewat Cloudflare Tunnel.
2. **Menjalankan untuk Pengembangan Lokal (Ngulik Kode):**
   [docs/panduan-pengembangan.md](docs/panduan-pengembangan.md) — Menjalankan `supabase`, `api/`, dan `web/` langsung dari source code, termasuk cara menjalankan pengujian (*test*) dan *lint*.
3. **Latihan Multi-Agent (Manager + 2 Worker):**
   [workshop-ai/README.md](workshop-ai/README.md) — Panduan melengkapi modul latihan agen di `workshop-ai/agents/manager.py`.
4. **Deploy Self-Hosted & Tugas Terjadwal:**
   - [deploy/README.md](deploy/README.md) — Menjalankan seluruh stack beserta Supabase *self-hosted*.
   - [docs/deploy/scheduled-tasks.md](docs/deploy/scheduled-tasks.md) — Pengaturan cron harian (kerja pagi, email ringkasan, dan pengingat).
5. **Dokumentasi Modul Tambahan:**
   - [mcp-cv/README.md](mcp-cv/README.md) — Menjalankan dan menghubungkan MCP Server CV fiktif.
   - [eval/README.md](eval/README.md) — Menguji akurasi screening AI terhadap label HR.

## Cara Berkolaborasi

### 1. Persiapan Awal

1. Clone repositori dan masuk ke folder proyek.
2. Ikuti [panduan pengembangan lokal](docs/panduan-pengembangan.md) hingga aplikasi berjalan.
3. Buat file `.env` dari masing-masing `.env.example` (`api/`, `web/`, dan root bila perlu). **Jangan pernah commit file `.env`** — file ini sudah diabaikan oleh `.gitignore`.

### 2. Alur Kerja Git

1. Jangan bekerja langsung di cabang utama. Buat cabang baru untuk setiap pekerjaan:
   ```bash
   git checkout -b fitur/nama-singkat
   ```
   Gunakan awalan sesuai jenis perubahan, misalnya `fitur/`, `perbaikan/`, `dokumentasi/`, atau `eval/`.
2. Lakukan perubahan dalam potongan kecil dan jelas. Satu commit sebaiknya berisi satu hal yang bisa dijelaskan dalam satu kalimat.
3. Tulis pesan commit yang deskriptif dalam kalimat perintah, misalnya `Tambah validasi nomor WhatsApp pada form konfirmasi`.
4. Sebelum membuka Pull Request, jalankan pemeriksaan yang relevan:
   - Backend: `cd api && uv run pytest`
   - Frontend: `cd web && pnpm lint && pnpm build`
   - Perubahan pada prompt atau logika screening: jalankan juga evaluasi di `eval/`.
5. Push cabang dan buka **Pull Request** ke cabang utama. Jelaskan apa yang berubah, alasannya, dan cara mengujinya.
6. Minimal satu anggota lain meninjau (*review*) PR sebelum digabung. Tanggapi komentar review dengan commit tambahan, bukan dengan menulis ulang riwayat yang sudah dibagikan.

### 3. Aturan Penting

- **Rahasia tidak masuk repositori:** kunci API, token, kata sandi, dan `.env` tidak boleh di-commit. Gunakan file `.env.example` untuk mendokumentasikan variabel baru tanpa nilai aslinya.
- **Data kandidat tidak masuk repositori:** CV asli untuk eval (`eval/cvs/`) dan `eval/labels.csv` tetap lokal. Gunakan CV fiktif dari `mcp-cv/` untuk latihan dan pengujian.
- **Gunakan database pengujian:** saat menjalankan `pytest`, pastikan `DATABASE_URL` mengarah ke database lokal yang kosong, bukan database produksi.
- **Migrasi database:** setiap perubahan skema dibuat sebagai file baru di `supabase/migrations/`. Jangan mengubah migrasi yang sudah pernah digabung.
- **Dokumentasi ikut diperbarui:** jika mengubah cara menjalankan, variabel lingkungan, atau perilaku fitur, perbarui file di `docs/` dan README terkait.
- **Lisensi kontribusi:** dengan mengirim kontribusi, Anda setuju bahwa kontribusi tersebut dilisensikan di bawah GPL v3 yang sama dengan proyek ini.

## Lisensi

Proyek ini menggunakan lisensi **GNU General Public License v3.0**. Lihat [LICENSE](LICENSE) untuk detail lengkapnya.
