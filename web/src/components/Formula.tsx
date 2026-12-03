/** Plain-text maths with ^{...} superscripts and _{...} subscripts. */
export function Formula({ text }: { text: string }) {
  const parts = text.split(/([\^_]\{[^}]*\})/g);
  return (
    <>
      {parts.map((part, i) =>
        part.startsWith("^{") ? <sup key={i}>{part.slice(2, -1)}</sup>
          : part.startsWith("_{") ? <sub key={i}>{part.slice(2, -1)}</sub>
            : <span key={i}>{part}</span>)}
    </>
  );
}
