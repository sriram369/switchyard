import { Breakable } from "@/components/breakable";

/** The lines of an app that change, as a diff. */
export function ChangedLines({ lines, className = "" }: { lines: { before: string; after: string }[]; className?: string }) {
  return (
    <pre className={`m-0 grid gap-y-3 whitespace-pre-wrap font-mono text-[13.5px] leading-6 ${className}`}>
      {lines.map((l) => (
        <code key={l.before} className="block">
          <Line sign="-">{l.before}</Line>
          <Line sign="+">{l.after}</Line>
        </code>
      ))}
    </pre>
  );
}

function Line({ sign, children }: { sign: "-" | "+"; children: string }) {
  const added = sign === "+";
  return (
    <span className={`grid grid-cols-[2.5ch_1fr] py-0.5 pl-3 pr-2 ${added ? "bg-accent-wash text-ink" : "text-muted"}`}>
      <span className={added ? "text-accent-ink" : ""}>{sign}</span>
      <span className="[overflow-wrap:anywhere]">
        <Breakable text={children} />
      </span>
    </span>
  );
}
