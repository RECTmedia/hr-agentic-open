"use client";

import { useState } from "react";
import { AiForm } from "./ai-form";
import { ChannelsForm } from "./channels-form";
import { CalcomForm } from "./calcom-form";
import { CompanyForm } from "./company-form";
import { InboxForm } from "./inbox-form";
import { IntegrationForm } from "./integration-form";
import { PortalForm } from "./portal-form";
import { StatusChip, type OnStatus, type Status } from "./status";

const CARDS = [
  ["channels", "Saluran"],
  ["company", "Perusahaan"],
  ["ai", "Model AI"],
  ["resend", "Resend"],
  ["calcom", "Jadwal wawancara"],
  ["openwa", "OpenWA"],
  ["portal", "Portal CV"],
  ["inbox", "Pesan belum dikenali"],
] as const;
type Key = (typeof CARDS)[number][0];

// The cards plus a one-line summary of what is connected, each card reporting its own status.
export function SettingsCards() {
  const [statuses, setStatuses] = useState<Partial<Record<Key, Status>>>({});
  const on = (k: Key): OnStatus => (s) => setStatuses((prev) => ({ ...prev, [k]: s }));
  const [channels, company, ai, resend, calcom, openwa, portal, inbox] = CARDS.map(([k]) => on(k));

  return (
    <>
      <ul aria-label="Ringkasan status" className="flex flex-wrap gap-2 -mt-3">
        {CARDS.map(([k, label]) => (
          <li key={k}><StatusChip status={statuses[k] ?? null} label={label} /></li>
        ))}
      </ul>
      <ChannelsForm onStatus={channels} />
      <CompanyForm onStatus={company} />
      <AiForm onStatus={ai} />
      <IntegrationForm provider="resend" onStatus={resend} />
      <CalcomForm onStatus={calcom} />
      <IntegrationForm provider="openwa" onStatus={openwa} />
      <PortalForm onStatus={portal} />
      <InboxForm onStatus={inbox} />
    </>
  );
}
