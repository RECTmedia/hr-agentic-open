"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

// Re-reads the board every 3 s while something is still screening; stops (and cleans up) once nothing is.
export function RefreshWhile({ active }: { active: boolean }) {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => router.refresh(), 3000);
    return () => clearInterval(t);
  }, [active, router]);
  return null;
}
