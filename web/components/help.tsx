"use client";

import { useId, useState } from "react";

// A "?" that explains something: hover shows the native tooltip; click, tap or Enter opens the text, so it also works on phones and keyboards.
export function Help({ text, className = "" }: { text: string; className?: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <span className={`relative inline-flex ${className}`}>
      <button
        type="button"
        className="help"
        title={text}
        aria-label={`Penjelasan: ${text}`}
        aria-expanded={open}
        aria-controls={id}
        // Inside a <summary> the click must not also fold the section.
        onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpen((o) => !o); }}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}
      >?</button>
      <span
        id={id}
        role="tooltip"
        hidden={!open}
        className="card absolute left-0 top-full z-20 mt-1 w-64 max-w-[80vw] p-2 text-xs font-normal leading-relaxed whitespace-normal normal-case shadow-[var(--shadow)]"
        style={{ color: "var(--ink)" }}
      >{text}</span>
    </span>
  );
}
