export function AiLabel({ children }: { children: React.ReactNode }) {
  return (
    <span className="ai-label">
      <span className="ms sm" aria-hidden="true">auto_awesome</span>
      {children}
    </span>
  );
}
