# Panduan Pengembangan Lokal

Panduan ini ditujukan bagi peserta atau pengembang yang ingin mempelajari, mengubah, dan menjalankan kode sumber (`api/`, `web/`, dan `mcp-cv/`) langsung di komputer lokal.

## Prasyarat

- **Python 3.12+** dan [**uv**](https://docs.astral.sh/uv/)
- **Node.js 22+** dan **pnpm 10+** (`corepack enable`)
- **Supabase CLI** dan **Docker / Podman** yang sedang berjalan (dibutuhkan oleh `supabase start` untuk menjalankan Postgres/Supabase lokal)
- Dependensi sistem untuk **WeasyPrint** (khusus pembuatan laporan PDF di `api/`):
  - **macOS (Homebrew):** `brew install pango libffi`
  - **Ubuntu/Debian:** `sudo apt-get install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libfontconfig1`

---

## 1. Jalankan Supabase Lokal

Dari folder utama repositori:

```bash
npx supabase@latest start
npx supabase@latest status -o env
```

Simpan nilai `API_URL`, `ANON_KEY`, `SERVICE_ROLE_KEY`, dan `DB_URL` yang ditampilkan.

---

## 2. Jalankan Backend (`api/`)

```bash
cd api
cp .env.example .env
```

Isi `api/.env` dengan nilai dari Supabase lokal (minimal `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, dan `OPENROUTER_API_KEY`; `LLM_MODEL` secara bawaan memakai `openai/gpt-6-luna`).

Pasang dependensi, jalankan migrasi database, buat akun HR lokal, lalu jalankan server:

```bash
uv sync
uv run python scripts/migrate.py
uv run python scripts/create_user.py hr@example.com 'KataSandi123' hr "HR Lokal"
uv run uvicorn app.main:app --reload --port 8000
```

API berjalan di `http://localhost:8000` (cek kesehatan di `http://localhost:8000/health`).

---

## 3. Jalankan Frontend (`web/`)

Buka terminal baru dari folder utama repositori:

```bash
cd web
cp .env.example .env.local
```

Sesuaikan `web/.env.local` dengan nilai `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, dan `NEXT_PUBLIC_API_URL=http://localhost:8000`.

Pasang dependensi dan jalankan server pengembangan:

```bash
pnpm install
pnpm dev
```

Aplikasi web dapat diakses di `http://localhost:3000`.

---

## 4. Opsional: Jalankan Portal CV Fiktif (`mcp-cv/`)

Jika ingin menguji fitur ambil CV dari portal MCP secara lokal:

```bash
export MCP_BEARER_TOKEN="dev-token-rahasia"
uv run mcp-cv/server.py --http --port 8001 --public-host localhost:8001
```

Lalu atur `MCP_CV_URL=http://localhost:8001/mcp` dan `MCP_CV_TOKEN=dev-token-rahasia` di `api/.env` (atau melalui menu **Pengaturan** di aplikasi).

---

## 5. Menjalankan Pengujian (*Test*) dan *Lint*

### Backend (`api/`)

> **Penting:** Pastikan `DATABASE_URL` mengarah ke database pengujian lokal yang kosong, **bukan** database produksi atau yang berisi data penting.

```bash
cd api
uv run pytest
```

### Frontend (`web/`)

```bash
cd web
pnpm lint
pnpm build
```
