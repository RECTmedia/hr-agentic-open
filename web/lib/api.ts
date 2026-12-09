import { createBrowserClient } from "@/lib/supabase/client";

// Client-side only: reads the session from the browser client. Server code passes its own token to the API.
export async function authToken(): Promise<string | undefined> {
  const { data } = await createBrowserClient().auth.getSession();
  return data.session?.access_token;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await authToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL}${path}`, { ...init, headers });
  if (!res.ok) throw await apiError(res);
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

// Builds the error for a failed response; the raw detail stays on it for callers that need the structured form.
export async function apiError(res: Response): Promise<ApiError> {
  let message = res.statusText || `Permintaan gagal (${res.status})`;
  let detail: unknown;
  try {
    detail = (await res.json()).detail;
    if (detail) message = typeof detail === "string" ? detail : JSON.stringify(detail);
  } catch {
    // Non-JSON error body: keep the status text.
  }
  return Object.assign(new Error(message), { status: res.status, detail });
}

export type ApiError = Error & { status?: number; detail?: unknown };

// Turns a failed api() call into one sentence for the person; a missing status means the request never got an answer.
export function apiMessage(e: unknown): string {
  const err = e as ApiError;
  if (err.status === undefined) return "Tidak bisa terhubung ke server. Periksa koneksi Anda lalu coba lagi.";
  if (typeof err.detail === "string") return err.detail;
  if (err.status === 403) return "Hanya HR yang bisa melakukan ini.";
  return `Terjadi kesalahan. Coba lagi. (kode ${err.status})`;
}
