import katex from "katex";
import "katex/dist/katex.min.css";
import { useMemo } from "react";

/** A LaTeX formula rendered by KaTeX (inline, or centred on its own line with `block`). */
export function Tex({ children, block }: { children: string; block?: boolean }) {
  const html = useMemo(() => katex.renderToString(children, { displayMode: !!block, throwOnError: false }), [children, block]);
  return block
    ? <div className="tex-block" dangerouslySetInnerHTML={{ __html: html }} />
    : <span dangerouslySetInnerHTML={{ __html: html }} />;
}
