"use client";

import { useState } from "react";
import { createBrowserClient } from "@/lib/supabase/client";

export default function LoginPage() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    const { error } = await createBrowserClient().auth.signInWithPassword({
      email: String(form.get("email")),
      password: String(form.get("password")),
    });
    if (error) {
      setError("Email dan kata sandi tidak cocok. Periksa lagi, lalu coba lagi.");
      setBusy(false);
      return;
    }
    // A full page load, not router.replace: Next keeps visited pages' state, so this form
    // would otherwise come back disabled on "Signing in", still holding the email, after sign-out.
    window.location.replace("/");
  }

  return (
    <main className="flex-1 grid place-items-center px-4 py-10">
      <div className="w-full max-w-sm">
        <p className="font-bold text-lg tracking-tight mb-6 text-center">Rekrutmen HR</p>
        {/* method post: a submit before the page's script has loaded must never put the password in the URL */}
        <form onSubmit={onSubmit} method="post" className="card p-6 space-y-4">
          <h1 className="text-xl font-bold tracking-tight">Masuk</h1>
          <div className="space-y-1.5">
            <label htmlFor="email" className="block">Email</label>
            <input id="email" name="email" type="email" autoComplete="email" required className="field" />
          </div>
          <div className="space-y-1.5">
            <label htmlFor="password" className="block">Kata sandi</label>
            <input id="password" name="password" type="password" autoComplete="current-password" required className="field" />
          </div>
          {error && (
            <p role="alert" className="flex items-start gap-2 text-sm rounded-lg px-3 py-2 bg-clay-tint text-clay">
              <span className="ms sm mt-0.5" aria-hidden="true">error</span>
              {error}
            </p>
          )}
          <button type="submit" disabled={busy} className="btn btn-primary w-full">
            {busy ? "Sedang masuk…" : "Masuk"}
          </button>
        </form>
      </div>
    </main>
  );
}
