import Image from "next/image";
import type { Metadata } from "next";
import { Frame } from "@/components/frame";
import { ExtLink, PageHead, Section } from "@/components/section";
import { figure, h3, text } from "@/components/type";
import { comparison } from "@/lib/claims";
import { GITHUB, blob, routerEval } from "@/lib/data";
import { int, pct } from "@/lib/format";
import firstScreenV1 from "@/public/story/v1.png";
import firstScreenV2 from "@/public/story/v2.png";

export const metadata: Metadata = { title: "From v1 to v2" };

export default function StoryPage() {
  return (
    <Frame>
      <PageHead title="From v1 to v2">
        v1 is release 0.1.0, from December 10, 2026. v2 is the work happening now, planned as release 2.0.0.
      </PageHead>
      <Section id="story">
        <VersionStory />
      </Section>
    </Frame>
  );
}

const FIRST_SCREENS = [
  {
    version: "v1",
    image: firstScreenV1,
    note: "Opened with shell commands",
    alt: "The v1 website: a headline, a paragraph of technical terms and a block of shell commands",
  },
  {
    version: "v2",
    image: firstScreenV2,
    note: "Opens with a switch that you can operate",
    alt: "The v2 website: a railway track from an app to the main model. The main model is frozen, and the request takes the track to the backup model",
  },
];

/** Before and after. */
function VersionStory() {
  const check = comparison();
  const router = routerSummary();
  const matched = (p: { quality: number }) => Math.round(p.quality * (router?.scored ?? 0));
  const rows = [
    {
      topic: "Trying it",
      v1: "A live demo that spent the author’s key.",
      v2: "Recorded requests on the site, and your own key on your computer.",
    },
    {
      topic: "Cheap or expensive model",
      v1: router
        ? `The automatic choice was as good as the expensive model on ${matched(router.policies.auto)} of ${router.scored} prompts. Always using the cheap one: ${matched(router.policies.always_fast)}, at ${pct(router.policies.always_fast.cost_usd / router.policies.auto.cost_usd, 0)} of the cost.`
        : "An automatic choice that was not measured.",
      v2: "Tested against four other simple rules. None clearly beat the cheap model, so your app picks.",
    },
    {
      topic: "Answers sent piece by piece",
      v1: "No.",
      v2: "Yes. A backup model can take over until the first words arrive. Tested with simulated models only.",
    },
    {
      topic: "Different from other gateways",
      v1: "No. Backup models and saved answers already existed elsewhere.",
      v2: check
        ? `It checks “done” reports of AI agents. False ones went from ${int(check.false_done_without)} to ${int(check.false_done_with)} in ${int(check.runs)} runs each.`
        : "It can check “done” reports of AI agents. Two small practice runs didn’t show that this helps.",
    },
  ];
  return (
    <>
      <div className="grid gap-x-10 gap-y-10 md:grid-cols-2">
        {FIRST_SCREENS.map((s) => (
          <figure key={s.version}>
            <Image src={s.image} alt={s.alt} sizes="(min-width: 768px) 580px, 100vw" className="h-auto w-full border border-line" />
            <figcaption className="mt-4 flex items-baseline gap-4">
              <span className={`text-[34px] sm:text-[44px] ${figure}`}>{s.version}</span> <span className={text}>{s.note}</span>
            </figcaption>
          </figure>
        ))}
      </div>
      <dl className="mt-20 grid gap-14">
        {rows.map((r) => (
          <div key={r.topic} className="grid gap-x-10 gap-y-4 md:grid-cols-2">
            <dt className={`md:col-span-2 ${h3}`}>{r.topic}</dt>
            <dd className={text}>
              <span className="block text-[15px] leading-6 text-muted">v1</span>
              {r.v1}
            </dd>
            <dd className={`border-l-[6px] border-accent pl-5 text-ink! ${text}`}>
              <span className="block text-[15px] leading-6 text-accent-ink">v2</span>
              {r.v2}
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-14 flex flex-wrap gap-x-6 gap-y-2">
        <ExtLink href={blob("docs/v1-to-v2.md")}>The full story</ExtLink>
        <ExtLink href={`${GITHUB}/tree/v0.1.0`}>The v1 code</ExtLink>
      </p>
    </>
  );
}

function routerSummary() {
  return routerEval?.summary as
    | {
        scored: number;
        policies: Record<"always_fast" | "auto", { quality: number; cost_usd: number }>;
      }
    | undefined;
}
