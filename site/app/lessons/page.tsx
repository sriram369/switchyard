import type { Metadata } from "next";
import { Frame } from "@/components/frame";
import { ExtLink, PageHead, Section } from "@/components/section";
import { h3, note, text } from "@/components/type";
import { blob } from "@/lib/data";
import { ms } from "@/lib/format";
import { poolStory } from "@/lib/home";

export const metadata: Metadata = { title: "What broke" };

export default function Page() {
  return (
    <Frame>
      <PageHead title="What broke, and what we changed">Four problems from testing, and how each was found.</PageHead>
      <Section id="lessons">
        <ol className="grid gap-16 sm:gap-20">
          {lessons().map((l) => (
            <li key={l.title} className="grid gap-x-16 gap-y-5 lg:grid-cols-[5fr_7fr]">
              <div>
                <h2 className={`${h3} text-[28px]! leading-[1.1]! sm:text-[36px]!`}>{l.title}</h2>
                <p className={`mt-3 max-w-[44ch] ${note}`}>Found by {l.found}</p>
              </div>
              <div className="max-w-[62ch]">
                <p className={text}>{l.happened}</p>
                <p className={`mt-4 border-l-[6px] border-accent pl-5 ${text} text-ink!`}>{l.changed}</p>
                <p className="mt-5">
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

function lessons() {
  const { before, after } = poolStory();
  return [
    {
      title: "Claude refused its own notes",
      happened:
        "Newer Claude models sign their private notes together with everything said before. Our check had asked Claude a question in between, which the app never saw. By Claude’s rules, the app’s next question then gets an error instead of an answer.",
      changed:
        "Switchyard now leaves out the notes that Claude would refuse, and tells the app. It did so in 18 real runs with Claude Haiku 5.5, and none got an error.",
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
    {
      title: "Our own server was the slow part",
      happened: `With 128 questions at once, the slowest 1 in 100 took ${ms(before.slowestMs)} or more, although the model behind it needed 50 ms.`,
      changed: `Another library now manages the connections, and the slowest 1 in 100 takes ${ms(after.slowestMs)}.`,
      found: "a speed test with simulated models.",
      href: "docs/adr/0003-aiohttp-for-upstream-calls.md",
    },
  ];
}
