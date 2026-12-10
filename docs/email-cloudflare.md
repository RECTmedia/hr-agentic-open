# Email: Kirim lewat SMTP, Terima Balasan lewat Cloudflare

Panduan ini menyiapkan email kandidat dua arah memakai domain sendiri:

- **Kirim:** aplikasi mengirim email lewat server SMTP Anda (mis. Mailtarget, atau server email hosting).
- **Terima:** kandidat membalas ke alamat khusus, misalnya `hr@balasan.domainanda.com`. Cloudflare Email Routing meneruskannya ke Worker [`cloudflare/email-worker.js`](../cloudflare/email-worker.js), lalu Worker mengirimkannya ke API (`/webhooks/email`). Agen kandidat membalas lewat email.

Resend tidak diperlukan pada jalur ini.

## Prasyarat

- DNS domain Anda dikelola di Cloudflare.
- Akun SMTP yang bisa login lewat port **587 dengan STARTTLS** (port 465 SSL belum didukung).
- Domain pengirim (bagian setelah `@` di `EMAIL_FROM`) sudah terverifikasi di layanan SMTP: SPF memuat server SMTP-nya dan kunci DKIM-nya sudah dipasang. Tanpa itu, balasan masuk spam atau ditolak.

> **Penting:** mengaktifkan Email Routing pada domain utama akan mengganti MX-nya. Kalau domain utama sudah dipakai untuk email (Microsoft 365, Google Workspace, hosting), **pakai subdomain khusus balasan**, misalnya `balasan.domainanda.com`.

## 1. Buat rahasia webhook

```bash
openssl rand -hex 32
```

Nilai yang sama dipakai di dua tempat: Worker (`WEBHOOK_SECRET`) dan hr-api (`EMAIL_WEBHOOK_SECRET`).

## 2. Aktifkan Email Routing untuk subdomain

Cloudflare → domain → **Email → Email Routing → Settings → Subdomains**, tambahkan `balasan.domainanda.com`. Cloudflare menambahkan tiga MX dan satu SPF untuk subdomain itu saja; MX domain utama tidak berubah.

## 3. Buat Worker

**Workers & Pages → Create → Worker**, beri nama `hr-email`, tempel isi `cloudflare/email-worker.js`, lalu **Deploy**. Di **Settings → Variables and Secrets** tambahkan:

| Nama | Jenis | Nilai |
|---|---|---|
| `API_URL` | Text | alamat API, mis. `https://api.domainanda.com` (tanpa `/` di akhir) |
| `WEBHOOK_SECRET` | **Secret** | rahasia dari langkah 1 |
| `FORWARD_TO` | Text | opsional: inbox HR yang menerima salinan setiap balasan (harus diverifikasi di Email Routing → Destination addresses) |

## 4. Arahkan alamat balasan ke Worker

**Email Routing → Routing rules → Create address**: `hr@balasan.domainanda.com`, aksi **Send to a Worker** → `hr-email`.

### Workshop: satu Worker untuk semua slot peserta

Worker yang sama bisa melayani 100 slot workshop sekaligus. Deploy sebagai `hr-workshop-email` dengan variabel `MASTER_SECRET` (**Secret**) dan `SLOT_DOMAIN` (`rectmedia.id`) sebagai ganti `API_URL`/`WEBHOOK_SECRET`, lalu arahkan **Catch-all address** Email Routing ke Worker itu. Email ke `hr-fortyone@balasan.rectmedia.id` diteruskan ke `https://hr-fortyone-api.rectmedia.id/webhooks/email`, ditandatangani dengan `HMAC-SHA256(MASTER_SECRET, "hr-fortyone")`. Portal workshop menghitung nilai yang sama (`EMAIL_WEBHOOK_MASTER`) dan menaruhnya di `.env` peserta sebagai `EMAIL_WEBHOOK_SECRET`. Alamat lain ditolak. Cek: `node cloudflare/email-worker.check.mjs`.

## 5. Atur hr-api

Isi di environment hr-api (Coolify, atau `.env`), lalu restart:

```
EMAIL_FROM=HR Perusahaan <hr@domainpengirim.com>
EMAIL_REPLY_TO=hr@balasan.domainanda.com
EMAIL_WEBHOOK_SECRET=<rahasia dari langkah 1>
SMTP_HOST=smtp.layanan-anda.com
SMTP_PORT=587
SMTP_STARTTLS=true
SMTP_USER=<username SMTP>
SMTP_PASSWORD=<password SMTP>
```

`SMTP_HOST` harus mengarah langsung ke server SMTP. Jangan pakai nama yang diproksi Cloudflare (awan oranye): proksi Cloudflare tidak meneruskan SMTP.

Selama `EMAIL_REDIRECT_TO` terisi, semua email ke kandidat dialihkan ke alamat itu (subjek diawali `[TEST to …]`). Kosongkan saat siap dipakai sungguhan.

## 6. Uji

1. Kirim email dari Gmail ke `hr@balasan.domainanda.com`.
2. Log hr-api menampilkan `POST /webhooks/email ... 200 OK`. API menjawab Worker segera, lalu agen membalas di latar belakang (gagal dicoba lagi 2 kali).
3. Pesan muncul di **Pesan belum dikenali** (balasan agen tidak ditampilkan di sana). Balasan agen tiba di inbox pengirim, atau di `EMAIL_REDIRECT_TO` bila terisi.

## Kalau tidak jalan

| Gejala | Penyebab |
|---|---|
| Worker mendapat 401 | `WEBHOOK_SECRET` dan `EMAIL_WEBHOOK_SECRET` berbeda |
| 503 | `EMAIL_WEBHOOK_SECRET` belum diisi atau hr-api belum di-restart |
| Pesan bertanda **Belum terverifikasi** | email pengirim tidak lolos DKIM/DMARC; agen sengaja tidak membalas |
| Log `email reply failed: EmailError` | lihat baris `SMTP send via … failed: …` di atasnya: `SMTPAuthenticationError` = login ditolak, `TimeoutError`/`ConnectionRefusedError` = server tidak terjangkau. Tidak ada baris itu? `SMTP_HOST` kosong, sehingga aplikasi memakai Resend |
| Balasan masuk spam | SPF/DKIM domain pengirim belum memuat server SMTP |

Setelah mengubah variabel di Coolify, periksa lagi bahwa semua `SMTP_*` masih ada.
