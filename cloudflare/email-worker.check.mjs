// Self-check for email-worker.js (no Worker runtime needed): node cloudflare/email-worker.check.mjs
import assert from "node:assert";
const { target } = await import("./email-worker.js");
const ws = await target("HR-FortyOne@balasan.rectmedia.id", { MASTER_SECRET: "m", SLOT_DOMAIN: "rectmedia.id" });
assert.equal(ws.url, "https://hr-fortyone-api.rectmedia.id");
assert.equal(ws.secret, "e45aa2393fab687e644559f59758f7b88bcca0b2f3b8eac1df0ac5d69ad9bf44");  // the workshop portal pins the same vector
assert.equal(await target("hr@balasan.rectmedia.id", { MASTER_SECRET: "m", SLOT_DOMAIN: "rectmedia.id" }), null);
assert.equal(await target("x-y@balasan.rectmedia.id", { MASTER_SECRET: "m", SLOT_DOMAIN: "rectmedia.id" }), null);
assert.deepEqual(await target("hr@balasan.rectmedia.id", { API_URL: "https://a", WEBHOOK_SECRET: "s" }), { url: "https://a", secret: "s" });
console.log("worker ok");
