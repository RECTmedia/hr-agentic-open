import Link from "next/link";
import { Suspense } from "react";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { UnmatchedInbox } from "../unmatched-inbox";

export const metadata = { title: "Pesan belum dikenali" };

const PER_PAGE = 20;

async function Content({ searchParams }: { searchParams: PageProps<"/pesan-belum-dikenali">["searchParams"] }) {
  const supabase = await createClient();
  const { data: auth } = await supabase.auth.getUser();
  if (!auth.user) redirect("/login");
  const { data: profile } = await supabase.from("profiles").select("role").eq("id", auth.user.id).single();
  const isCeo = profile?.role === "ceo";
  const raw = (await searchParams).page;
  const page = Math.max(1, parseInt(Array.isArray(raw) ? raw[0] : raw ?? "1", 10) || 1);
  return (
    <>
      <main className="max-w-6xl mx-auto w-full px-4 sm:px-6 py-8 flex flex-col gap-4">
        <nav aria-label="Jejak halaman" className="text-sm muted">
          <Link href="/beranda" className="inline-flex items-center min-h-6 text-teal hover:underline">Beranda</Link> / Pesan belum dikenali
        </nav>
        <UnmatchedInbox key={page} canAct={!isCeo} page={page} perPage={PER_PAGE} full />
      </main>
    </>
  );
}

export default function UnmatchedPage(props: PageProps<"/pesan-belum-dikenali">) {
  return (
    <Suspense>
      <Content searchParams={props.searchParams} />
    </Suspense>
  );
}
