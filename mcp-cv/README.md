# Server MCP CV Fiktif (`mcp-cv/`)

Server MCP (*Model Context Protocol*) ini menyediakan **2.000 CV fiktif** untuk menguji alur rekrutmen pada perusahaan di Indonesia. Dataset mencakup CV berbahasa Indonesia dan Inggris beserta istilah keahlian dan jabatan eksekutif yang umum digunakan. Setiap data memuat ID stabil, nama dan kontak fiktif, domisili, posisi incaran, ringkasan profil, riwayat kerja bertanggal, pendidikan, keahlian, label kualitas uji (*expected quality*), serta teks CV siap baca.

## Komposisi Dataset

**Batch pertama (1.000 CV)** mencakup 30 posisi (teknik, keuangan, HR, penjualan, pemasaran, operasional, data, keamanan informasi, produk, dan kepatuhan):

| Level | Jumlah CV |
|---|---:|
| Staff | 700 |
| Manager | 250 |
| C-level | 50 (5%) |

Setiap kategori kualitas (`very_good`, `good`, `normal`, dan `bad`) masing-masing berjumlah 250 CV. Kolom `expected_quality` hanya digunakan sebagai label evaluasi — kirimkan kolom `cv_text` saja ke model screening bila ingin membandingkan hasil AI dengan label tersebut.

**Batch kedua — Talent Pool Sample (1.000 CV)** menambahkan 44 posisi lainnya lengkap dengan departemen, ekspektasi gaji bulanan (IDR), dan tanggal masuk *talent pool*.

Atur variabel lingkungan `MCP_CV_EMAIL` (misalnya `anda@gmail.com`) untuk mengganti alamat email seluruh 2.000 CV dengan alias `+` unik (`anda+cv-0001@gmail.com` dan `anda+talent-pool-1001@gmail.com`). Jika dikosongkan, server memakai alamat bawaan.

## Menghubungkan Klien MCP (Stdio)

Dengan **Python 3.12+** dan **uv**, konfigurasikan klien MCP untuk menjalankan server via `stdio` (ganti path dengan lokasi absolut folder repositori Anda):

```json
{
  "mcpServers": {
    "dummy-cvs": {
      "command": "uv",
      "args": ["run", "/path/absolut/ke/mcp-cv/server.py"]
    }
  }
}
```

Saat pertama kali dijalankan, `uv` otomatis memasang dependensi SDK MCP. Server ini berdiri sendiri dan tidak memerlukan kredensial API maupun koneksi database.

## Daftar *Tools*

- `cv_catalog`: mengembalikan jumlah CV dan daftar judul posisi resmi (*canonical*).
- `list_cvs`: menerima filter opsional `position`, `level` (`staff`, `manager`, `c_level`), `quality`, dan `language` (`id`, `en`). Gunakan nama posisi sesuai output `cv_catalog`, termasuk untuk CV berbahasa Indonesia.

Contoh pemanggilan `list_cvs`:

```json
{"level": "manager", "position": "Finance Manager", "language": "id", "quality": "good"}
```

Untuk membaca seluruh katalog secara bertahap (*pagination*), mulai dari `{"limit": 50}` lalu ulangi dengan nilai `next_offset` yang dikembalikan hingga bernilai `null`.

## Mode HTTP Publik dengan Bearer Token

Gunakan mode ini jika klien MCP terhubung melalui Streamable HTTP dengan header `Authorization`. Server akan mengembalikan HTTP `401` apabila token kosong atau salah.

```bash
export MCP_BEARER_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run mcp-cv/server.py --http --public-host cv-mcp.example.com
```

Secara bawaan layanan mendengar di `127.0.0.1:8000`. Untuk penggunaan di VPS, gunakan *reverse proxy* HTTPS (misalnya Caddy) agar hanya endpoint `/mcp` yang terekspos:

```caddy
cv-mcp.example.com {
    reverse_proxy /mcp 127.0.0.1:8000
}
```

Untuk hosting berbasis container, tambahkan `--host 0.0.0.0` di dalam container lalu arahkan jaringan internal ke port `8000`. Berikan URL `https://cv-mcp.example.com/mcp` beserta header `Authorization: Bearer <token>` kepada klien MCP.

### Pengujian Endpoint

```bash
curl -i http://127.0.0.1:8000/mcp \
  -H "Authorization: Bearer $MCP_BEARER_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  --data '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

Permintaan dengan token valid akan mengembalikan HTTP `200` beserta daftar *tool*, sedangkan tanpa header `Authorization` akan mengembalikan HTTP `401`.
