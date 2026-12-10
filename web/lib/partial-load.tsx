// A page whose queries partly failed still renders what it has: each failure is logged with Supabase's real error
// (a missing column after a skipped migration, a rate limit, ...) so the web container log says what to fix, and the
// page shows a short warning instead of crashing (React #441 in production).
type Result = { error: { message: string; code?: string } | null };

export function logFailed(page: string, results: Record<string, Result>): boolean {
  const failed = Object.entries(results).filter(([, r]) => r.error);
  for (const [name, r] of failed) console.error(`[${page}] query ${name} failed: ${r.error!.code ?? "-"} ${r.error!.message}`);
  return failed.length > 0;
}

export function PartialLoadNote() {
  return (
    <p role="alert" className="flex items-start gap-2 text-sm rounded-lg px-3 py-2 bg-clay-tint text-clay">
      <span className="ms sm mt-0.5" aria-hidden="true">error</span>
      Sebagian data tidak bisa dimuat. Coba muat ulang halaman. Bila tetap muncul, minta admin memeriksa log aplikasi web.
    </p>
  );
}
