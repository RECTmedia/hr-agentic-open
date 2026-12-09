# Latihan Multi-Agent: Manager + 2 Worker

Folder ini digunakan oleh aplikasi Rekrutmen HR saat mode latihan (`WORKSHOP_W9_ENABLED=true`) aktif. Ubah kode pada `agents/manager.py`; setiap perubahan langsung dibaca pada event berikutnya tanpa perlu *build* ulang.

## Tugas

Lengkapi tiga fungsi bertanda `LATIHAN` di `agents/manager.py`:

1. **`manager`**: pilih worker dan tugas dari `ROUTES` berdasarkan `state["event"]`, lalu catat delegasinya dengan `await tools.delegate(worker, task)`.
2. **`penilai_cv`**: ringkas hasil `await tools.read_screening()` dalam satu kalimat tanpa menilai ulang CV.
3. **`penjadwal`**:
   - Untuk tugas `link_undangan` → panggil `await tools.booking_link()` satu kali.
   - Untuk tugas `bahan_wawancara` → panggil `await tools.make_brief()` satu kali.

## Aturan yang Tidak Boleh Diubah

- Gunakan tepat **2 worker**: **Penilai CV** dan **Penjadwal & Wawancara**. Keputusan rekrutmen tetap harus disetujui oleh HR.
- Hasil akhir graph harus memuat kunci `result`.
- Batas waktu eksekusi: **20 detik** untuk pembuatan link undangan dan **90 detik** untuk pembuatan bahan wawancara.
- Jangan memanggil layanan eksternal lain dan jangan mencetak data pribadi kandidat ke log.

## Cara Melihat Hasil

Buka halaman **Tim Agent → bagian Latihan workshop**, serta lihat jejak kerja (*work trail*) pada halaman detail kandidat. Jika kode latihan belum selesai, worker akan tampil berstatus **Gagal** dan aplikasi otomatis memakai jalur cadangan sehingga alur tetap berjalan hingga tahap booking.

Referensi jawaban tersedia di `jawaban/manager.py`.
