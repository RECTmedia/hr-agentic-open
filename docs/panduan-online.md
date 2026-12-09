# Panduan Menjalankan Aplikasi Rekrutmen HR (Versi Online)

Panduan ini membantu Anda menjalankan aplikasi Rekrutmen HR dengan agen AI (screening CV, penjadwalan wawancara, dan portal kandidat) di laptop sendiri, tetapi dapat diakses dari internet melalui domain Anda (misalnya `https://app.namaanda.dpdns.org`). Dengan begitu, kandidat bisa membalas melalui WhatsApp dan email, sementara database tersimpan aman di Supabase Cloud milik Anda walaupun laptop dimatikan.

## Prasyarat

- **Podman Desktop** yang sudah berjalan dengan fitur Compose terpasang (buka **Settings → Resources**, pilih **Setup** pada kartu **Compose**). Pastikan berfungsi dengan menjalankan `podman compose version`.
- RAM minimal **8 GB** dan koneksi internet untuk unduhan *image* pertama kali.
- Akun email untuk mendaftar **Supabase**, **Cloudflare**, dan **DigitalPlat** (semuanya memiliki paket gratis).
- API key **OpenRouter** (buat di [openrouter.ai](https://openrouter.ai)).

> **Catatan:** Kerjakan **Langkah 3 (domain)** paling lambat sehari sebelumnya, karena propagasi *nameserver* baru terkadang membutuhkan beberapa jam hingga aktif.

> Aplikasi ini tidak membuka port ke `localhost` — satu-satunya jalur masuk adalah melalui domain Anda lewat Cloudflare Tunnel.

---

## 1. Unduh Repositori dan Siapkan `.env`

Unduh kode aplikasi (melalui `git clone` atau tombol **Code → Download ZIP** lalu ekstrak), kemudian buka **Terminal** (Mac/Linux) atau **PowerShell** (Windows) di folder utama repositori.

Salin berkas contoh konfigurasi menjadi `.env`:

```bash
cp .env.example .env
```

> **Penting:** Isi terlebih dahulu seluruh nilai **WAJIB** di `.env` sebelum menjalankan aplikasi. Jika ada nilai wajib yang masih kosong, perintah pada Langkah 5 akan menolak berjalan dengan pesan `fill in NAMA_VARIABEL in .env`.

Buka `.env` dengan editor teks (VS Code, Notepad, atau TextEdit) dan perhatikan hal berikut:

- **Windows (Notepad):** saat menyimpan, pilih **Save as type: All files** dan pastikan nama berkas tetap `.env` (bukan `.env.txt`).
- **Mac (TextEdit):** buka menu **Format → Make Plain Text** sebelum menyunting.
- **Keamanan:** berkas `.env` berisi kunci rahasia — jangan dibagikan ke grup atau diunggah ke repositori publik.

---

## 2. Buat Database di Supabase Cloud

1. Buka [supabase.com](https://supabase.com), daftar atau masuk, lalu klik **New project**.
   - Isi nama proyek (misalnya `hr-workshop`), buat **Database password**, dan **simpan kata sandi tersebut**.
   - Gunakan kata sandi **hanya dari huruf dan angka** minimal 16 karakter. Karakter seperti `@ # / ? %` dapat merusak format alamat database. Jika memakai tombol **Generate a password**, periksa hasilnya dan buat ulang bila mengandung simbol tersebut.
   - Pilih region **Southeast Asia (Singapore)**, lalu klik **Create new project**.
   - Pada bagian **Security** (atau **Advanced**), biarkan **Enable Data API** dan **Automatically expose new tables** tetap aktif agar aplikasi dapat membaca data.
2. Tunggu sekitar 2 menit sampai proyek siap. Tabel tidak perlu dibuat manual karena aplikasi akan membuatnya otomatis saat pertama kali dijalankan (Langkah 5).
3. Klik **Connect** di bagian atas, pilih tab **Session pooler**, lalu salin alamat koneksi tersebut. Ganti `[YOUR-PASSWORD]` dengan kata sandi database dari langkah 2.1.
4. Buka **Project Settings → API Keys → Legacy API keys**, lalu salin kunci **anon** dan **service_role**.
5. Buka **Project Settings → Data API**, lalu salin **Project URL**.
6. Buka **Authentication → Sign In / Providers**, matikan **Allow new users to sign up**, lalu klik **Save**. Akun HR dibuat otomatis oleh aplikasi; tanpa langkah ini, orang lain dapat mendaftar akun di proyek Supabase Anda.

Simpan kelima nilai tersebut (alamat Session pooler, `anon`, `service_role`, Project URL, dan kata sandi database) di catatan sementara. **Kunci `service_role` bersifat rahasia** — jangan dibagikan kepada siapa pun.

**Tanda berhasil:** proyek Anda berstatus hijau (*Active*) di dashboard Supabase.

---

## 3. Siapkan Domain Gratis, Cloudflare, dan Tunnel

1. Buka [dash.cloudflare.com](https://dash.cloudflare.com) dan buat akun.
2. Buka [domain.digitalplat.org](https://domain.digitalplat.org), daftar, lalu pilih domain gratis (misalnya `namaanda.dpdns.org`).
3. Di Cloudflare, klik **Add a domain**, ketik domain Anda, lalu pilih paket **Free**. Cloudflare akan menampilkan **dua nameserver**.
4. Kembali ke DigitalPlat, buka pengaturan domain Anda, lalu masukkan kedua nameserver dari Cloudflare.
5. Tunggu sampai Cloudflare menandai domain Anda sebagai **Active** (biasanya beberapa menit, kadang hingga beberapa jam).
6. Di dashboard Cloudflare, buka **Networking → Tunnels**, klik **Create a tunnel**, beri nama `hr-workshop`, lalu klik **Create Tunnel**.
7. Dari perintah instalasi yang ditampilkan, salin **token** tunnel (teks panjang setelah `--token` atau `install`).

**Tanda berhasil:** domain berstatus **Active** dan tunnel `hr-workshop` muncul di daftar tunnel (status awal **Inactive** adalah hal normal hingga Langkah 5 dijalankan).

---

## 4. Lengkapi Berkas `.env`

Masukkan setiap nilai di antara tanda kutip tunggal `'...'` pada berkas `.env`:

| Variabel | Status | Isi dengan |
|---|---|---|
| `DATABASE_URL` | **WAJIB** | Alamat **Session pooler** (Langkah 2.3) dengan `[YOUR-PASSWORD]` yang sudah diganti |
| `SUPABASE_URL` | **WAJIB** | **Project URL** (Langkah 2.5) |
| `SUPABASE_ANON_KEY` | **WAJIB** | Kunci **anon** (Langkah 2.4) |
| `SUPABASE_SERVICE_KEY` | **WAJIB** | Kunci **service_role** (Langkah 2.4) |
| `WEB_ORIGIN` | **WAJIB** | `https://app.` + domain Anda |
| `API_URL` | **WAJIB** | `https://api.` + domain Anda |
| `TUNNEL_TOKEN` | **WAJIB** | Token tunnel Cloudflare (Langkah 3.7) |
| `WORKSHOP_HR_EMAIL`, `WORKSHOP_HR_PASSWORD` | **WAJIB** | Email dan kata sandi untuk masuk ke aplikasi HR (buat sendiri) |
| `COMPANY_NAME` | Bawaan tersedia | Nama perusahaan yang ditampilkan ke kandidat (boleh dibiarkan atau diubah) |
| `EMAIL_FROM` | Bawaan tersedia | Alamat pengirim email (biarkan bawaan hingga Anda memakai domain terverifikasi di Resend) |
| `RESEND_API_KEY`, `EMAIL_REDIRECT_TO`, `RESEND_WEBHOOK_SECRET` | Opsional | Email lewat Resend — dapat diisi nanti melalui menu **Pengaturan** di aplikasi |
| `CALCOM_WEBHOOK_SECRET` | Opsional | Booking lewat Cal.com — dapat diisi nanti melalui menu **Pengaturan** |
| `OPENWA_URL`, `OPENWA_API_KEY`, `OPENWA_SESSION`, `WHATSAPP_WEBHOOK_SECRET` | Opsional | WhatsApp lewat OpenWA — dapat diisi nanti melalui menu **Pengaturan** |
| `WHATSAPP_ALLOWED_NUMBERS` | Opsional | Daftar nomor WhatsApp yang pesannya diproses, dipisah koma (misalnya `'0812-3456-7890, +6285711112222'`). Jika kosong dan `WHATSAPP_ALLOW_ALL_NUMBERS='false'`, tidak ada pesan masuk yang diproses |
| `WHATSAPP_ALLOW_ALL_NUMBERS` | Opsional | `'false'` (bawaan) hanya memproses nomor pada daftar di atas; `'true'` memproses pesan dari semua nomor |
| `MCP_CV_EMAIL` | Opsional | Email dasar untuk 2.000 CV fiktif di portal `mcp-cv` (otomatis membentuk alias `+cv-0001`, `+talent-pool-1001`, dst.). Kosongkan untuk memakai bawaan |

> **Catatan:** Ke-9 variabel berstatus **WAJIB** di atas tidak boleh kosong. Nilai opsional boleh dibiarkan kosong (fitur terkait nonaktif) dan dapat diisi kapan saja lewat menu **Pengaturan** di dalam aplikasi.

Setelah `.env` disimpan, buka dashboard Supabase → **Authentication → URL Configuration**, lalu atur **Site URL** ke `https://app.` + domain Anda.

**Tanda berhasil:** semua 9 variabel **WAJIB** sudah terisi tanpa ada tanda kutip yang hilang.

---

## 5. Jalankan Aplikasi dan Tambahkan Rute Tunnel

Dari folder utama repositori, jalankan:

```bash
podman compose up -d
```

Unduhan pertama membutuhkan waktu beberapa menit. Setelah selesai, tunggu sekitar 1 menit karena aplikasi sedang membuat tabel database dan akun HR Anda.

Untuk memperbarui aplikasi ke versi terbaru, jalankan kembali perintah yang sama — Compose akan menarik *image* `latest` terbaru dari GHCR dan mengganti container yang berubah.

Selanjutnya, buka dashboard Cloudflare:

1. Masuk ke **Networking → Tunnels**, lalu pilih `hr-workshop` setelah statusnya menjadi **Healthy**.
2. Buka **Routes → Add route → Published application**, lalu tambahkan satu rute untuk setiap baris berikut:

   | Subdomain | Domain | Service URL |
   |---|---|---|
   | `app` | domain Anda | `http://web:3000` |
   | `api` | domain Anda | `http://api:8000` |

   Jika formulir memisahkan kolom **Type** dan **URL**, pilih **HTTP** dan masukkan alamat tanpa awalan `http://` (cukup `web:3000` dan `api:8000`).

3. Klik **Add route** untuk menyimpan masing-masing rute.

**Tanda berhasil:** `podman compose ps` menampilkan keempat layanan (`api`, `web`, `mcp-cv`, `cloudflared`) berjalan, tunnel berstatus **Healthy**, dan kedua rute tampil di tab **Routes**.

---

## 6. Masuk ke Aplikasi dan Isi Kunci OpenRouter

1. Buka `https://app.` + domain Anda di browser.
2. Masuk menggunakan email dan kata sandi yang Anda isi di `.env` (`WORKSHOP_HR_EMAIL` dan `WORKSHOP_HR_PASSWORD`).
3. Buka menu **Pengaturan**, tempel API key OpenRouter Anda pada kolom **API key OpenRouter**, klik **Simpan**, lalu klik **Tes model**. Secara bawaan aplikasi memakai model `openai/gpt-6-luna` (dapat diganti kapan saja di kolom **ID model**).

**Tanda berhasil:** muncul pesan **Model … menjawab. Key dan model siap dipakai.**

---

## 7. Opsional: Integrasi Email, Cal.com, dan WhatsApp

Masuk sebagai HR lalu buka menu **Pengaturan**. Setiap perubahan yang disimpan di kartu layanan akan langsung berlaku tanpa perlu me-restart aplikasi.

### Email lewat Resend

1. Daftar di [resend.com](https://resend.com) dan buat **API key**.
2. Di kartu **Email (Resend)**, isi **Kunci akses Resend** dan **Alamat pengirim**.
   - Jika pengirimnya masih `onboarding@resend.dev`, isi **Alamat tujuan uji coba** dengan alamat email akun Resend Anda.
   - Untuk mengirim email langsung ke kandidat, gunakan alamat pengirim dari domain yang terverifikasi di Resend dan kosongkan **Alamat tujuan uji coba**.
3. Jika menggunakan Resend Inbound, arahkan event `email.received` ke URL API Anda dengan path `/webhooks/resend`. Salin *signing secret* (`whsec_…`) dari dashboard Resend ke kolom **Secret webhook Resend**.
4. Klik **Simpan**.

### Cara Membuat Secret Webhook (Cal.com & OpenWA)

1. Buka [Bitwarden Password Generator](https://bitwarden.com/password-generator/) (secret dibuat langsung di browser).
2. Pilih **Password**, atur panjang **Characters** ke **40**, centang **A-Z**, **a-z**, dan **0-9**, lalu nonaktifkan simbol.
3. Klik **Copy password** dan gunakan hasilnya pada layanan terkait. Jika mengaktifkan kedua layanan, klik **Regenerate password** agar masing-masing memiliki secret berbeda.

### Booking Wawancara lewat Cal.com

1. Arahkan webhook Cal.com ke URL API Anda dengan path `/webhooks/calcom`.
2. Tempel secret yang baru dibuat ke pengaturan webhook Cal.com.
3. Di kartu **Jadwal wawancara (Cal.com)** pada aplikasi, tempel secret yang sama ke **Secret webhook Cal.com**, lalu klik **Simpan**.

### WhatsApp lewat OpenWA

1. Di kartu **WhatsApp (OpenWA)**, isi **URL API OpenWA**, **Kunci akses OpenWA**, dan **ID sesi OpenWA**.
2. Di dashboard OpenWA, tambahkan webhook menuju URL API Anda dengan path `/webhooks/whatsapp` dan pilih event `message.received`.
3. Tempel secret yang sama pada pengaturan webhook OpenWA dan kolom **Secret webhook WhatsApp** di aplikasi, lalu klik **Simpan**.

### Kerja Pagi

Untuk penggunaan interaktif, Anda tidak perlu menyiapkan jadwal otomatis: tekan tombol **Jalankan kerja pagi sekarang** di halaman **Beranda** kapan saja.

---

## Mematikan dan Menghidupkan Kembali

- **Mematikan:** `podman compose down` (data tetap tersimpan aman di Supabase Cloud Anda).
- **Menghidupkan kembali / memperbarui image:** `podman compose up -d` dari folder utama repositori.

---

## Pemecahan Masalah (Troubleshooting)

| Gejala | Solusi |
|---|---|
| `podman compose up` menolak jalan dengan pesan `fill in … in .env` | Masih ada variabel **WAJIB** yang kosong di `.env`. Lengkapi seluruh variabel wajib pada Langkah 4, lalu jalankan ulang. |
| Alamat `app.` menampilkan error `502` atau `1033` dari Cloudflare | Periksa `podman compose ps`, pastikan status tunnel **Healthy** di Cloudflare, dan cek kembali **Service URL** rute pada Langkah 5. |
| Halaman terbuka tetapi tidak bisa masuk | Tunggu sekitar 1 menit setelah container berjalan. Jika masih gagal, cek log dengan `podman compose logs --tail=20 api` (pastikan menghapus kunci/kata sandi bila ingin membagikan log). |
| Log API terus menulis `menunggu database` | `DATABASE_URL` tidak valid. Pastikan memakai alamat **Session pooler** dan kata sandi sudah diganti. Jika kata sandi mengandung simbol `@ # / ? %`, ubah kata sandi di Supabase (**Database → Settings → Reset database password**) menjadi huruf dan angka saja. |
| `no such file` saat `cp .env.example .env` di Windows | Pastikan Anda berada di folder utama repositori (tempat `docker-compose.yml` berada) dan jalankan dari PowerShell; periksa dengan perintah `dir .env.example`. |
| Ingin mengubah pengaturan Resend, Cal.com, atau OpenWA | Buka menu **Pengaturan** di aplikasi, ubah kolom pada kartu layanan, lalu klik **Simpan**. |
| Ingin mengubah koneksi Supabase atau token tunnel | Simpan perubahan pada `.env`, lalu jalankan kembali `podman compose up -d`. |
| Ingin memperbarui ke versi terbaru | Tarik perubahan terbaru (`git pull`) atau unduh ulang folder repositori (pertahankan berkas `.env` Anda), lalu jalankan `podman compose up -d`. |

Aplikasi versi online ini menggunakan akun dan kunci milik Anda sendiri. Simpan berkas `.env` secara lokal dan jangan pernah dibagikan ke publik.
