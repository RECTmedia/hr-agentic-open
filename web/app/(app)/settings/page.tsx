import { Suspense } from "react";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { SettingsCards } from "./settings-cards";

export const metadata = { title: "Pengaturan" };

async function SettingsContent() {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  const { data: profile } = await supabase.from("profiles").select("role").eq("id", auth.user.id).single();
  const isHr = profile?.role !== "ceo";

  return (
    <>
      <main className="max-w-3xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-6">
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-bold tracking-tight">
            Pengaturan
          </h1>
          {isHr && <p className="text-sm muted">Identitas perusahaan dan sambungan ke layanan lain. Tiap kartu disimpan sendiri.</p>}
        </div>
        {isHr ? (
          <SettingsCards />
        ) : (
          <p className="card p-4 muted">Pengaturan hanya bisa diubah oleh HR.</p>
        )}
      </main>
    </>
  );
}

export default function SettingsPage() {
  return (
    <Suspense>
      <SettingsContent />
    </Suspense>
  );
}
