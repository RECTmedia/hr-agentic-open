export function Evidence({ quote }: { quote: string }) {
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <span className="ms sm text-[color:var(--ink-2)] self-center" aria-hidden="true">format_quote</span>
      <q className="mark">{quote}</q>
    </span>
  );
}

// Text the assistant quotes in curly quotes gets the CV-evidence highlight; <q> draws the quote marks again.
export function Quoted({ text }: { text: string }) {
  return text.split(/(“[^”]+”)/).map((part, i) => (i % 2 ? <q key={i} className="mark">{part.slice(1, -1)}</q> : part));
}
