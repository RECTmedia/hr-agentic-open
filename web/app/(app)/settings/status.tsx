"use client";

import { useEffect } from "react";

// A card's connection status, from what its form already loaded. null: still loading.
export type Status = { tone: "ok" | "warn" | "none"; text: string } | null;
export type OnStatus = (s: Status) => void;

const CHIP = { ok: "chip chip-teal", warn: "chip chip-clay", none: "chip" } as const;
const ICON = { ok: "check_circle", warn: "error", none: "radio_button_unchecked" } as const;

export function StatusChip({ status, label }: { status: Status; label?: string }) {
  if (!status) return null;
  return (
    <span className={CHIP[status.tone]}>
      <span className="ms sm" aria-hidden="true">{ICON[status.tone]}</span>
      {label ? `${label}: ` : ""}{status.text}
    </span>
  );
}

// Tells the page summary whenever the card's status changes.
export function useReport(onStatus: OnStatus, status: Status) {
  const key = status ? `${status.tone}|${status.text}` : "";
  useEffect(() => onStatus(status), [key]); // eslint-disable-line react-hooks/exhaustive-deps -- key is the status
}
