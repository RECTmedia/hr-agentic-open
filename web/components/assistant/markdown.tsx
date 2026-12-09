import { Children, type ReactNode } from "react";
import Link from "next/link";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { Quoted } from "@/components/evidence";

// Curly-quoted CV evidence keeps its highlight inside any block the reply uses.
const quoted = (children: ReactNode) => Children.map(children, (c) => (typeof c === "string" ? <Quoted text={c} /> : c));

const components: Components = {
  p: ({ children }) => <p>{quoted(children)}</p>,
  li: ({ children }) => <li>{quoted(children)}</li>,
  td: ({ children }) => <td>{quoted(children)}</td>,
  th: ({ children }) => <th scope="col">{quoted(children)}</th>,
  // The page owns h1 and h2: a reply's headings sit below them.
  h1: ({ children }) => <h3>{children}</h3>,
  h2: ({ children }) => <h3>{children}</h3>,
  h3: ({ children }) => <h3>{children}</h3>,
  h4: ({ children }) => <h4>{children}</h4>,
  table: ({ children }) => (
    <div className="md-table" tabIndex={0} role="region" aria-label="Tabel">
      <table>{children}</table>
    </div>
  ),
  a: ({ href, children }) => {
    // an app page opens beside the chat without reloading it (a plain <a> would drop the conversation)
    if (href?.startsWith("/") && !href.startsWith("//")) return <Link href={href}>{children}</Link>;
    const outside = !!href && /^https?:/i.test(href);
    return (
      <a href={href} {...(outside ? { target: "_blank", rel: "noopener noreferrer" } : {})}>
        {children}
        {outside && <span className="sr-only"> (tab baru)</span>}
      </a>
    );
  },
  img: () => null, // the agent never shows pictures
};

// An Agent HR reply as Markdown (lists, bold, headings, tables). Raw HTML is dropped and unsafe links are removed.
export function Markdown({ text }: { text: string }) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components} skipHtml>
        {text}
      </ReactMarkdown>
    </div>
  );
}
