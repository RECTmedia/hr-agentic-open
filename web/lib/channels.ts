// What GET /channels/status returns (api/app/channels.py). ok: true works, false broken, null unknown or not set up.
export type Channel = { ok: boolean | null; detail: string };
export type ChannelStatus = { whatsapp: Channel; email_send: Channel; email_receive: Channel; checked_at: string };
export const CHANNELS = [
  ["whatsapp", "WhatsApp"],
  ["email_send", "Pengiriman email"],
  ["email_receive", "Balasan email"],
] as const;
