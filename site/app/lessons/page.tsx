import type { Metadata } from "next";
import { Frame } from "@/components/frame";
import { ExtLink, Section, SectionTitle } from "@/components/section";
import { blob } from "@/lib/data";

export const metadata: Metadata = { title: "What broke" };

export default function Page() {
  return (
    <Frame>
      {/* What went wrong */}
      <Section id="lessons">
        <SectionTitle page id="lessons-title" lead="Three problems from testing, and how each was found.">
          What went wrong, and what we changed
        </SectionTitle>
        <ol className="mt-10 divide-y divide-line border-y border-line">
          {LESSONS.map((l) => (
            <li key={l.title} className="grid gap-x-8 gap-y-2 py-7 sm:grid-cols-[210px_1fr]">
              <div>
                <h3 className="text-balance text-[17px] font-medium leading-6 tracking-[-0.02em] text-ink">{l.title}</h3>
                <p className="mt-1.5 text-[12.5px] leading-5 text-muted">Found by {l.found}</p>
              </div>
              <div className="text-[14.5px] leading-6">
                <p className="text-ink-2">{l.happened}</p>
                <p className="mt-2 text-ink">{l.changed}</p>
                <p className="mt-2.5">
                  <ExtLink href={blob(l.href)}>The details</ExtLink>
                </p>
              </div>
            </li>
          ))}
        </ol>
      </Section>
    </Frame>
  );
}

const LESSONS = [
  {
    title: "Claude refused its own notes",
    happened:
      "Newer Claude models sign their private notes together with everything said before. Our check had asked Claude a question in between, which the app never saw. By Claude’s rules, the app’s next question then gets an error instead of an answer.",
    changed: "Switchyard now leaves out the notes that Claude would refuse, and tells the app. It did so in 18 real runs with Claude Haiku 5.5, and none got an error.",
    found: "a code review against Anthropic’s rules, then a strict fake model. A real Claude never showed us the error.",
    href: "docs/adr/0008-claim-check.md#the-models-thinking",
  },
  {
    title: "Half an answer that looked whole",
    happened:
      "A real Llama model stopped at exactly its limit of 8,192 tokens, in the middle of a list of 372 actions. The provider didn’t say that the answer was cut off.",
    changed: "Switchyard now compares the length with the limit itself, and the check never calls half an answer fine.",
    found: "a real call, during a ClaimBench run.",
    href: "docs/adr/0012-prompt-caching.md#decision-4-show-what-the-provider-reported-and-nothing-else",
  },
  {
    title: "An error for a question nobody asked",
    happened:
      "When an agent has read its work back, the check asks it to compare. If the model refused that extra question, the app got the error, although its own question was fine.",
    changed: "Switchyard now sends the app’s own question too, and the app gets that answer.",
    found: "ClaimBench, which had seen a real model’s answers refused, then a code review and a test.",
    href: "docs/adr/0008-claim-check.md#read-back-look-before-you-say-done",
  },
];
