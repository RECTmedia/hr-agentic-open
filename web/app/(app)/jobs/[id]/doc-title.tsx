"use client";

import { useEffect } from "react";

// The tab shows the job title. Metadata stays static (see page.tsx), so the title is set after hydration.
export function DocTitle({ title }: { title: string }) {
  useEffect(() => {
    document.title = `${title} · Rekrutmen HR`;
  }, [title]);
  return null;
}
