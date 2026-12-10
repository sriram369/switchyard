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
  // Ordered lists keep the model's own numbers (via `start`), so "repeat step 2" still points at
  // a visible "2." even when a paragraph interrupts the list.
  let ordered: number | null = null;

  const flush = () => {
    const k = `b${blocks.length}`;
    if (paragraph.length) {
      blocks.push(<p key={k}>{inline(paragraph.join(" "), k)}</p>);
      paragraph = [];
    }
    if (list.length) {
      const items = list.map((item, j) => <li key={j}>{inline(item, `${k}-${j}`)}</li>);
      blocks.push(
        ordered !== null ? (
          <ol key={`${k}-l`} start={ordered} className="list-decimal space-y-1 pl-6">
            {items}
          </ol>
        ) : (
          <ul key={`${k}-l`} className="list-disc space-y-1 pl-5">
            {items}
          </ul>
        ),
      );
      list = [];
      ordered = null;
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
    const item = /^\s*(?:([-*])|(\d+)\.)\s+(.*)$/.exec(line);
    if (heading) {
      flush();
      blocks.push(
        <p key={`b${blocks.length}`} className="font-semibold text-ink">
          {inline(heading[1], `h${blocks.length}`)}
        </p>,
      );
    } else if (item) {
      const number = item[2] ? Number(item[2]) : null;
      // A switch between bullets and numbers starts a new list.
      if (paragraph.length || (list.length && (number === null) !== (ordered === null))) flush();
      if (!list.length) ordered = number;
      list.push(item[3]);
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
