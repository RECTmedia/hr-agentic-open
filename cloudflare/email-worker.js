// Cloudflare Email Worker: candidates' replies to the recruiting Reply-To address (e.g. balasan@example.com).
// 1. Forwards a copy to HR's inbox first, so nothing is lost if the API is down.
// 2. Sends the raw email to the API, signed with WEBHOOK_SECRET (same value as EMAIL_WEBHOOK_SECRET in hr-api).
// Variables (Worker settings): API_URL (https://api.example.com), WEBHOOK_SECRET (secret),
// FORWARD_TO (HR's inbox; must be a verified destination address in Email Routing).
// Workshop mode (one Worker for every participant slot): set MASTER_SECRET (secret) and SLOT_DOMAIN (rectmedia.id)
// instead of API_URL/WEBHOOK_SECRET. Mail to hr-fortyone@balasan... goes to https://hr-fortyone-api.<SLOT_DOMAIN>,
// signed with HMAC-SHA256(MASTER_SECRET, "hr-fortyone") in hex: the workshop portal shows each slot that same value.
const MAX_RAW = 12 * 1024 * 1024; // same as the API: a CV of up to 10 MB with its encoding
const HEADERS_PEEK = 64 * 1024; // a bigger email goes as its start only, so the API can tell the sender it is too big

function toBase64(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

export async function hmacHex(secret, text) {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(text)));
  return [...mac].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Where this email goes and the secret to sign it with; null for an address that is no workshop slot.
export async function target(to, env) {
  if (!env.MASTER_SECRET) return { url: env.API_URL, secret: env.WEBHOOK_SECRET };
  const slug = String(to).split("@")[0].toLowerCase();
  if (!/^hr-[a-z]+$/.test(slug)) return null;
  return { url: `https://${slug}-api.${env.SLOT_DOMAIN}`, secret: await hmacHex(env.MASTER_SECRET, slug) };
}

export default {
  async email(message, env, ctx) {
    const dest = await target(message.to, env);
    if (!dest) {
      message.setReject("Unknown address");
      return;
    }
    if (env.FORWARD_TO) {
      try { await message.forward(env.FORWARD_TO); } catch (e) { console.log("forward to HR failed", String(e)); }
    }
    const raw = new Uint8Array(await new Response(message.raw).arrayBuffer());
    const tooBig = raw.length > MAX_RAW; // HR has the full copy either way
    const body = JSON.stringify({ from: message.from, to: message.to, raw: toBase64(tooBig ? raw.subarray(0, HEADERS_PEEK) : raw), too_big: tooBig });
    const headers = { "Content-Type": "application/json", "X-Email-Signature": "sha256=" + (await hmacHex(dest.secret, body)) };
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const res = await fetch(`${dest.url}/webhooks/email`, { method: "POST", headers, body });
        if (res.ok || (res.status >= 400 && res.status < 500)) return; // done, or refused for good
      } catch (e) {
        console.log("API not reachable", String(e));
      }
      await new Promise((r) => setTimeout(r, 2000 * (attempt + 1)));
    }
    // Never reject the email: the candidate would get a bounce. HR has the forwarded copy.
  },
};
