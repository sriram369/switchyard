import { Fragment } from "react";

/**
 * A command or an address that may wrap after a slash or a comma, not inside a word. A word with a
 * hyphen, such as "not-needed", stays in one piece while it fits. `<wbr>` adds no
 * character, so selecting and copying the text still gives exactly what was typed. A piece must not
 * inherit the hanging indent of the line around it, or it slides over the letters before it.
 */
export function Breakable({ text }: { text: string }) {
  const parts = text.split(/(?<=[/,])(?=[^/\s])/);
  return parts.map((part, i) => (
    <Fragment key={i}>
      {i > 0 && <wbr />}
      {part.split(/(\S*-\S*)/).map((word, j) =>
        word.includes("-") ? (
          <span key={j} className="inline-block indent-0">
            {word}
          </span>
        ) : (
          word
        ),
      )}
    </Fragment>
  ));
}
