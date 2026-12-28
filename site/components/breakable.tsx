import { Fragment } from "react";

/**
 * A command or an address that may wrap after a slash or a comma, not inside a word. A word with a
 * hyphen, such as "not-needed", stays in one piece while it fits. `<wbr>` adds no
 * character, so selecting and copying the text still gives exactly what was typed.
 */
export function Breakable({ text }: { text: string }) {
  const parts = text.split(/(?<=[/,])(?=[^/\s])/);
  return parts.map((part, i) => (
    <Fragment key={i}>
      {i > 0 && <wbr />}
      {part.split(/(\S*-\S*)/).map((word, j) =>
        word.includes("-") ? (
          <span key={j} className="inline-block">
            {word}
          </span>
        ) : (
          word
        ),
      )}
    </Fragment>
  ));
}
