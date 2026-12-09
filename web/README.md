# Frontend Aplikasi Rekrutmen HR (`web/`)

Antarmuka web yang dibangun dengan **Next.js** (App Router), **Tailwind CSS**, dan **Supabase SSR**.

## Menjalankan Secara Lokal

Pastikan backend (`api/`) dan Supabase lokal sudah berjalan (lihat [docs/panduan-pengembangan.md](../docs/panduan-pengembangan.md)).

```bash
cp .env.example .env.local
pnpm install
pnpm dev
```

Aplikasi akan berjalan di `http://localhost:3000`.

## Perintah Penting

| Perintah | Keterangan |
|---|---|
| `pnpm dev` | Menjalankan server pengembangan lokal |
| `pnpm lint` | Memeriksa aturan ESLint |
| `pnpm build` | Membangun *production bundle* (mode `standalone`) |
| `pnpm start` | Menjalankan hasil *build* produksi |
