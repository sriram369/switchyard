import type { ReactNode } from "react";

/*
 * Renders a model reply's common Markdown (fenced code, headings, lists, **bold**, `code`) as
 * React nodes. Never uses innerHTML: model output is untrusted, so anything else stays plain text.
 */

function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  const pattern = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/g;
  let last = 0;
  let i = 0;
  for (const match of text.matchAll(pattern)) {
    const at = match.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const token = match[0];
    out.push(
      token.startsWith("**") ? (
        <strong key={`${key}-${i}`} className="font-semibold text-ink">
          {token.slice(2, -2)}
        </strong>
      ) : (
        <code key={`${key}-${i}`} className="bg-tray px-1 font-mono text-[0.9em] text-ink">
          {token.slice(1, -1)}
        </code>
      ),
    );
    last = at + token.length;
    i += 1;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function ReplyText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let paragraph: string[] = [];
  let list: string[] = [];

  const flush = () => {
    const k = `b${blocks.length}`;
    if (paragraph.length) {
      blocks.push(<p key={k}>{inline(paragraph.join(" "), k)}</p>);
      paragraph = [];
    }
    if (list.length) {
      blocks.push(
        <ul key={`${k}-l`} className="list-disc space-y-1 pl-5">
          {list.map((item, j) => (
            <li key={j}>{inline(item, `${k}-${j}`)}</li>
          ))}
        </ul>,
      );
      list = [];
    }
  };

  for (let n = 0; n < lines.length; n += 1) {
    const line = lines[n];
    if (line.trimStart().startsWith("```")) {
      flush();
      const code: string[] = [];
      n += 1;
      while (n < lines.length && !lines[n].trimStart().startsWith("```")) code.push(lines[n++]);
      blocks.push(
        <pre key={`b${blocks.length}`} className="overflow-x-auto bg-tray p-3 font-mono text-[12.5px] leading-5 text-ink">
          {code.join("\n")}
        </pre>,
      );
      continue;
    }
    const heading = /^#{1,6}\s+(.*)$/.exec(line);
    const item = /^\s*(?:[-*]|\d+\.)\s+(.*)$/.exec(line);
    if (heading) {
      flush();
      blocks.push(
        <p key={`b${blocks.length}`} className="font-semibold text-ink">
          {inline(heading[1], `h${blocks.length}`)}
        </p>,
      );
    } else if (item) {
      if (paragraph.length) flush();
      list.push(item[1]);
    } else if (!line.trim()) {
      flush();
    } else {
      if (list.length) flush();
      paragraph.push(line.trim());
    }
  }
  flush();
  return <div className="space-y-3">{blocks}</div>;
}
