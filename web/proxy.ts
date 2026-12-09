import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

// Next 16 renamed middleware.ts to proxy.ts; this is the same request hook.
export async function proxy(request: NextRequest) {
  let response = NextResponse.next({ request });
  // Cache-Control etc. from the library, so a CDN never serves one user's Set-Cookie to another.
  let cacheHeaders: Record<string, string> = {};

  const supabase = createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
    {
      cookies: {
        getAll: () => request.cookies.getAll(),
        setAll(toSet, headers) {
          toSet.forEach(({ name, value }) => request.cookies.set(name, value));
          response = NextResponse.next({ request });
          toSet.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
          cacheHeaders = headers;
          Object.entries(headers).forEach(([k, v]) => response.headers.set(k, v));
        },
      },
    },
  );

  // Also refreshes an expiring session and writes the new cookies onto the response.
  const { data } = await supabase.auth.getClaims();
  const signedIn = !!data?.claims;
  const onLogin = request.nextUrl.pathname === "/login";
  const path = request.nextUrl.pathname;
  // public candidate pages, no login: the confirmation link and the careers page
  const candidatePage = path.startsWith("/konfirmasi/") || path === "/karir" || path.startsWith("/karir/");
  if (!signedIn && !onLogin && !candidatePage) {
    return redirectWithCookies(request, response, cacheHeaders, "/login");
  }
  if (signedIn && onLogin) {
    // The claims check is local, so a deleted user or a session revoked elsewhere still passes it,
    // while every page asks the server and sends them back here. Ask the server too, or that loops.
    const { data: user } = await supabase.auth.getUser();
    if (user.user) return redirectWithCookies(request, response, cacheHeaders, "/");
    await supabase.auth.signOut({ scope: "local" }); // drop the dead session so the form starts clean
  }
  return response;
}

function redirectWithCookies(request: NextRequest, from: NextResponse, headers: Record<string, string>, path: string) {
  const to = NextResponse.redirect(new URL(path, request.url));
  from.cookies.getAll().forEach((c) => to.cookies.set(c));
  Object.entries(headers).forEach(([k, v]) => to.headers.set(k, v));
  return to;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)"],
};
