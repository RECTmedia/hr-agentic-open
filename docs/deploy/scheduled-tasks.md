# Pengaturan Tugas Terjadwal (*Scheduled Tasks*)

Aplikasi memiliki tiga endpoint terjadwal pada layanan `api`. Setiap pemanggilan menggunakan metode `POST` dengan header `X-Cron-Secret`. API akan menolak permintaan jika:

- `503` — variabel `CRON_SECRET` di server masih kosong.
- `401` — nilai header `X-Cron-Secret` tidak cocok.

Anda dapat memasangnya di penjadwal *platform hosting* (misalnya **Scheduled Tasks** pada layanan `api` di Coolify) atau cron sistem yang berjalan di dalam container `api`. Karena container sudah memiliki Python dan variabel `CRON_SECRET`, perintah berikut tidak memerlukan `curl` (sesuaikan port jika container tidak berjalan di `8000`):

```bash
python -c "import os,urllib.request as u; r=u.Request('http://localhost:8000/cron/daily-agent', method='POST', headers={'X-Cron-Secret': os.environ['CRON_SECRET']}); print(u.urlopen(r, timeout=900).read().decode())"
```

Gunakan perintah yang sama untuk dua tugas lainnya dengan mengganti *path* endpoint sesuai tabel berikut:

| Tugas | Path | Jadwal (WIB) | Cron (UTC) | Jika terpicu dua kali |
|---|---|---|---|---|
| Kerja pagi (*morning run*) | `/cron/daily-agent` | 06.30, Senin–Jumat | `30 23 * * 0-4` | Panggilan kedua mengembalikan `{"status": "skipped"}`. Satu hari hanya memiliki satu baris `agent_runs` berdasarkan tanggal WIB. |
| Email ringkasan pagi | `/cron/daily-email` | 07.00, Senin–Jumat | `0 0 * * 1-5` | Panggilan kedua mengembalikan `{"status": "skipped"}`. Satu hari hanya memiliki satu baris `daily_emails`. |
| Pengingat (*reminders*) | `/cron/reminders` | Setiap jam | `0 * * * *` | Tidak ada pengiriman ganda. Setiap kandidat menerima maksimal satu pengingat per tahap (baris unik di `reminders`). |

Jadwal cron di atas mengasumsikan zona waktu server adalah **UTC** (standar sebagian besar server cloud/Coolify). Minggu–Kamis pukul 23.30 UTC sama dengan Senin–Jumat pukul 06.30 WIB.

## Batas Waktu (*Timeout*)

Proses kerja pagi berjalan di dalam permintaan HTTP dan dapat memakan waktu beberapa menit (hingga 40 panggilan model dan 30 panggilan *tool*). Parameter `timeout=900` (15 menit) pada perintah Python membatasi durasi tersebut. Jika penjadwal di platform Anda memiliki pengaturan *timeout* sendiri, atur minimal **900 detik**.

## Penanganan Jika Proses atau Email Gagal

Proses yang gagal akan tetap berstatus `failed` untuk tanggal tersebut, dan HR akan melihat pemberitahuan di halaman **Beranda**. Proses yang terputus akibat container restart juga otomatis ditandai `failed` (`Restarted`) saat API menyala kembali. Hal yang sama berlaku untuk pengiriman email harian.

Jika ingin mengulang proses pada hari yang sama, hapus baris tanggal terkait terlebih dahulu, lalu jalankan ulang tugasnya secara manual:

```sql
DELETE FROM agent_runs WHERE run_date = '2026-12-09';   -- otomatis menghapus kartu pagi terkait (ON DELETE CASCADE)
DELETE FROM daily_emails WHERE run_date = '2026-12-09';
```

Email ringkasan pagi hanya menyertakan ringkasan kerja pagi jika prosesnya selesai sebelum pukul 07.00 WIB; jika belum, email akan memberi tahu bahwa proses pagi belum selesai sambil tetap menyertakan angka rekrutmen terkini.
