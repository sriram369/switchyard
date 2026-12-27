import Image from "next/image";
import Link from "next/link";
import type { Metadata } from "next";
import { ArrowLeft } from "@phosphor-icons/react/dist/ssr";
import { Frame, gutter } from "@/components/frame";
import { ExtLink } from "@/components/section";
import { comparison } from "@/lib/claims";
import { GITHUB, blob, routerEval } from "@/lib/data";
import { int, pct } from "@/lib/format";
import firstScreenV1 from "@/public/story/v1.png";
import firstScreenV2 from "@/public/story/v2.png";

export const metadata: Metadata = { title: "From v1 to v2" };

export default function StoryPage() {
  return (
    <Frame>
      <article className={`pb-20 pt-10 sm:pt-14 ${gutter}`}>
        <Link href="/" className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
          <ArrowLeft size={14} aria-hidden /> Switchyard
        </Link>
        <h1 className="mt-6 font-serif text-[30px] font-normal leading-[1.15] tracking-[-0.02em] text-ink sm:text-[38px]">
          From v1 to v2
        </h1>
        <p className="mt-3 max-w-[640px] text-[15px] leading-6 text-ink">
          v1 is release 0.1.0, from December 10, 2026. v2 is the work happening now, planned as release 2.0.0.
        </p>
        <VersionStory />
      </article>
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
    note: "Opens with the problem",
    alt: "The v2 website: a picture of one question answered by a backup model, above three measured results",
  },
];

/** Before and after. The last row needs the measured comparison, so this page can't go live without it. */
function VersionStory() {
  const { values } = comparison();
  const router = routerSummary();
  const matched = (p: { quality: number }) => Math.round(p.quality * (router?.scored ?? 0));
  const rows = [
    {
      topic: "Trying it",
      v1: "A live demo that spent the author's key.",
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
      v2: values.false_done_with === null || values.false_done_without === null
        ? "Not measured yet: the check of false \"done\" reports."
        : `It checks "done" reports of AI agents. False ones went from ${int(values.false_done_without)} to ${int(values.false_done_with)} in ${int(values.runs)} runs each.`,
    },
  ];
  return (
    <>
      <div className="mt-10 grid gap-6 sm:grid-cols-2 sm:gap-4">
        {FIRST_SCREENS.map((s) => (
          <figure key={s.version}>
            <Image
              src={s.image}
              alt={s.alt}
              sizes="(min-width: 640px) 420px, 100vw"
              className="h-auto w-full border border-line"
            />
            <figcaption className="mt-2.5 text-[13.5px] leading-5 text-muted">
              <span className="font-medium text-ink">{s.version}</span> {s.note}
            </figcaption>
          </figure>
        ))}
      </div>
      <dl className="mt-10 divide-y divide-line border-y border-line">
        {rows.map((r) => (
          <div key={r.topic} className="grid gap-x-4 gap-y-2 py-5 sm:grid-cols-[180px_1fr_1fr]">
            <dt className="text-[14.5px] font-medium leading-6 text-ink">{r.topic}</dt>
            <dd className="text-[14.5px] leading-6 text-muted">
              <span className="mr-2 font-mono text-[12px]">v1</span>
              {r.v1}
            </dd>
            <dd className="text-[14.5px] leading-6 text-ink">
              <span className="mr-2 font-mono text-[12px] text-accent-ink">v2</span>
              {r.v2}
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-5 flex flex-wrap gap-x-5 gap-y-2">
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
