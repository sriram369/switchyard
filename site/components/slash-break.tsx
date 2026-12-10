import { Fragment } from "react";

/** Renders a model path like "openrouter/anthropic/claude-haiku-5.5" with a line-break chance after each slash */
export function SlashBreak({ text }: { text: string }) {
  const parts = text.split("/");
  return (
    <>
      {parts.map((p, i) => (
        <Fragment key={i}>
          {p}
          {i < parts.length - 1 && (
            <>
              /<wbr />
            </>
          )}
        </Fragment>
      ))}
    </>
  );
}
