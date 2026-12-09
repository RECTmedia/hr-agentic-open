# Menjalankan Seluruh Aplikasi secara Self-Hosted (Docker / Podman Compose)

Berkas `docker-compose.yml` di folder ini menjalankan ketiga *image* aplikasi dari GHCR (`ghcr.io/rectmedia/hr-agentic-api`, `-web`, dan `-mcp-cv`) bersama **Supabase self-hosted** (Postgres, Auth, PostgREST, Realtime, Storage, dan Kong) dalam satu host. Konfigurasi ini ditempatkan terpisah di `deploy/` agar berkas `.env` dan konfigurasi Supabase-nya tidak bercampur dengan setup pengembangan lokal (`api/.env`, `web/.env.local`, `supabase/`).

Bagian Supabase mengacu pada compose resmi *self-hosting* Supabase (varian Kong) yang diringkas sesuai layanan yang dipakai aplikasi. Folder `deploy/supabase/` menyimpan `kong.yml`, *entrypoint*, SQL inisialisasi, dan skrip `generate-keys.sh`.

## Menjalankan Aplikasi

```bash
cd deploy
cp .env.example .env
sh supabase/generate-keys.sh --update-env   # mengisi secret Supabase ke .env
openssl rand -hex 32                        # tempel hasilnya sebagai MCP_BEARER_TOKEN di .env
docker compose up -d                        # atau: podman compose up -d
```

- **Web:** `http://localhost:3100`
- **API:** `http://localhost:8100/health`
- **Supabase (Kong):** `http://localhost:8200`
- Saat pertama kali berjalan, container `api` akan menerapkan migrasi di `supabase/migrations/` (setelah Postgres, Auth, dan Storage siap), termasuk mendaftarkan tabel *realtime*. Jika migrasi gagal, cek log dengan `docker compose logs api`.
- Buat akun staf pertama (pendaftaran publik dimatikan secara bawaan):

```bash
docker compose exec api python scripts/create_user.py anda@example.com 'KataSandi123' hr "Nama Anda"
```

- **Menghentikan layanan:** `docker compose down` (data tetap tersimpan di volume `hr-agentic_*`; gunakan `docker compose down -v` untuk menghapus data).

Port bawaan memakai `3100/8100/8200` agar tidak bentrok dengan Supabase lokal (`54321/54322`) atau server dev (`3000/8000`). Anda dapat mengubahnya di `deploy/.env`.

## Mengganti Domain atau URL Supabase

*Image* `web` di GHCR dibangun dengan alamat *placeholder* (`deploy/publish.sh`). Saat container dijalankan, `web/docker-entrypoint.sh` mengganti *placeholder* tersebut dengan nilai `SUPABASE_PUBLIC_URL`, `ANON_KEY`, dan `API_PUBLIC_URL` dari `.env`. Artinya, mengganti domain atau kunci cukup dengan memperbarui `.env` lalu menjalankan ulang `docker compose up -d web` tanpa *build* ulang. Layanan `api` dan `mcp-cv` juga membaca konfigurasi secara *runtime*.

Satu pengecualian: variabel `DEMO_STOP_AT_INTERVIEW` disisipkan saat *build time* (nilai bawaan `false`). Untuk mengubahnya, bangun ulang *image* `web` secara lokal:

```bash
docker compose build web && docker compose up -d web
```

Container `web` dan `api` memanggil `SUPABASE_PUBLIC_URL` dan `API_PUBLIC_URL` dari sisi server juga, sehingga alamat tersebut harus dapat dijangkau baik dari browser maupun dari dalam container. Di server produksi, gunakan domain HTTPS asli di belakang *reverse proxy* dan samakan `WEB_PUBLIC_URL`. Untuk uji coba lokal di Mac (OrbStack / Docker Desktop), `host.docker.internal` bekerja di kedua sisi.

## Mempublikasikan Image Baru (Untuk Maintainer)

```bash
podman login ghcr.io     # gunakan token GitHub dengan izin write:packages
sh deploy/publish.sh     # jalankan dari commit bersih; membangun linux/amd64 + arm64, menandai <short sha> & latest, lalu push
```

- Untuk *build* lokal tanpa mendorong ke registry: `PUSH=0 PLATFORM=linux/arm64 sh deploy/publish.sh`
- Untuk menguji *image* hasil *build* dengan stack *self-hosted*: `IMAGE_TAG=$(git rev-parse --short HEAD) podman compose -f deploy/docker-compose.yml up -d`
- Pastikan visibilitas *package* di GHCR berstatus **Public** agar pengguna dapat menarik *image* tanpa perlu `docker login` / `podman login`.
