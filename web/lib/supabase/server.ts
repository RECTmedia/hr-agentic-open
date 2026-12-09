import { createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";
import { io } from "next/cache";
import type { Database } from "@/lib/database.types";

export async function createClient() {
  const cookieStore = await cookies();
  // supabase-js reads the clock when it checks token expiry; keep that out of any prerender.
  await io();
  return createServerClient<Database>(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
    {
      cookies: {
        getAll: () => cookieStore.getAll(),
        setAll(toSet) {
          try {
            toSet.forEach(({ name, value, options }) => cookieStore.set(name, value, options));
          } catch {
            // Called from a Server Component, which can't set cookies or response headers; proxy.ts refreshes the session and sets the no-store headers.
          }
        },
      },
    },
  );
}
