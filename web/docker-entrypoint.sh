#!/bin/sh
# The GHCR web image (deploy/publish.sh) is built with placeholder addresses so one image serves every workshop
# participant: here, at start, SUPABASE_URL / SUPABASE_ANON_KEY / API_URL replace them in the built files.
# An image built with real NEXT_PUBLIC_* values (e.g. Coolify or a local build) has no placeholders: nothing changes.
# shortcut: NEXT_PUBLIC_DEMO_STOP_AT_INTERVIEW is folded at build time, so it stays as built (false in the GHCR image).
set -e
swap() {
  [ -n "$2" ] || return 0
  grep -rlF "$1" .next server.js 2>/dev/null | xargs -r sed -i "s#$1#$2#g"
}
swap https://supabase.placeholder.invalid "$SUPABASE_URL"
swap placeholder-anon-key "$SUPABASE_ANON_KEY"
swap https://api.placeholder.invalid "$API_URL"
exec "$@"
