import { apiError, authToken } from "@/lib/api";

export type ReportKind = "attention" | "finalists";
export type ReportFormat = "pdf" | "xlsx";

// Pulls the file name out of Content-Disposition; filename* (UTF-8) wins over the ASCII fallback.
function fileName(header: string | null, fallback: string): string {
  const star = header?.match(/filename\*\s*=\s*UTF-8''([^;]+)/i)?.[1];
  if (star) {
    try {
      return decodeURIComponent(star.trim());
    } catch {
      // Malformed escape: fall through to the plain filename.
    }
  }
  return header?.match(/filename\s*=\s*"?([^";]+)"?/i)?.[1]?.trim() || fallback;
}

// Fetches the report with the bearer token and saves it through a temporary link. Failures throw the same error shape as api().
export async function downloadReport(kind: ReportKind, format: ReportFormat, jobId?: string): Promise<void> {
  const token = await authToken();
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/reports/${kind}.${format}${query}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
  if (!res.ok) throw await apiError(res);

  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName(res.headers.get("Content-Disposition"), `${kind}.${format}`);
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000); // some Safari and Firefox versions cancel the save on a synchronous revoke
}
