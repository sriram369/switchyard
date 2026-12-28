import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowRight } from "@phosphor-icons/react/dist/ssr";
import { Breakable } from "@/components/breakable";
import { CopyCommand } from "@/components/copy-command";
import { WideFrame, wide } from "@/components/frame";
import { Rollout } from "@/components/home/rollout";
import { SpeedRails } from "@/components/home/speed-rails";
import { Switch } from "@/components/home/switch";
import { changedLines } from "@/lib/claims";
import { blob, tree } from "@/lib/data";
import { ms } from "@/lib/format";
import { poolStory, realAnswer, rolloutLines, switchTest } from "@/lib/home";

const title = "text-balance text-[34px] font-medium leading-[1.05] tracking-[-0.04em] text-ink sm:text-[52px]";
const text = "text-[17px] leading-[27px] text-ink-2";
const link = "text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink";

export default function Home() {
  const pool = poolStory();
  return (
    <WideFrame>
      <section aria-labelledby="hero-title" className={`pb-20 pt-9 sm:pb-28 sm:pt-12 ${wide}`}>
        <h1
          id="hero-title"
          className="max-w-[17ch] text-[42px] font-medium leading-[0.98] tracking-[-0.05em] text-ink sm:text-[64px] lg:max-w-none lg:text-[96px]"
        >
          When one AI model fails, <span className="lg:block">your app still answers.</span>
        </h1>
        <p className="mt-5 max-w-[54ch] text-[18px] leading-7 text-ink-2 sm:text-[20px] sm:leading-[30px]">
          Switchyard is a small server between your app and models like Claude and GPT. If one stops, the next one answers.
        </p>
        <div className="mt-8 sm:mt-6">
          <Switch test={switchTest()} />
        </div>
      </section>

      <InFront />

      <section aria-labelledby="rollout-title" className={`pb-20 sm:pb-28 ${wide}`}>
        <h2 id="rollout-title" className={title}>
          Add it to a live app, one step at a time
        </h2>
        <Rollout lines={rolloutLines()} />
      </section>

      <section aria-labelledby="story-title" className="bg-tray">
        <div className={`py-20 sm:py-24 ${wide}`}>
          <h2 id="story-title" className={title}>
            Our own server was the slow part
          </h2>
          <SpeedRails before={pool.before.perSecond} after={pool.after.perSecond} />
          <div className={`mt-10 grid gap-x-16 gap-y-5 md:grid-cols-2 ${text}`}>
            <p>
              We sent Switchyard 128 questions at once. The slowest 1 in 100 took {ms(pool.before.slowestMs)} or more, although
              the simulated model behind it needed 50 ms. We guessed that it had too few open connections and allowed more. It got
              slower.
            </p>
            <p>
              The cause was the library that managed those connections. With another one, the slowest 1 in 100 dropped to{" "}
              {ms(pool.after.slowestMs)}. A short version of this test now runs on every change, so it can’t come back unnoticed.
            </p>
          </div>
          <p className="mt-8 flex flex-wrap gap-x-8 gap-y-3 text-[16px]">
            <a href={blob("docs/adr/0003-aiohttp-for-upstream-calls.md")} className={link}>
              How we found it
            </a>
            <Link href="/lessons" className={link}>
              What else broke
            </Link>
          </p>
        </div>
      </section>

      <section aria-labelledby="limits-title" className={`grid gap-x-16 gap-y-10 py-20 sm:py-28 lg:grid-cols-[5fr_7fr] ${wide}`}>
        <h2 id="limits-title" className={title}>
          What it doesn’t do
        </h2>
        <ul className="grid gap-9">
          {LIMITS.map((l) => (
            <li key={l.title}>
              <h3 className="text-[22px] font-medium leading-7 tracking-[-0.025em] text-ink">{l.title}</h3>
              <p className={`mt-2 max-w-[62ch] ${text}`}>{l.text}</p>
            </li>
          ))}
        </ul>
      </section>
    </WideFrame>
  );
}

/** What changes in the app, next to what came back for one real question. */
function InFront() {
  const answer = realAnswer();
  const back = [
    { label: "Which model answered", value: answer.model, header: "x-switchyard-target" },
    { label: "What it cost", value: `$${answer.cost}`, header: "x-switchyard-cost-usd" },
    { label: "Which feature pays, by the name you gave it", value: answer.feature, header: "x-switchyard-feature" },
  ];
  return (
    <section aria-labelledby="front-title" className={`pb-20 sm:pb-28 ${wide}`}>
      <h2 id="front-title" className={title}>
        Put it in front of your app
      </h2>
      <div className="mt-10 grid gap-x-16 gap-y-12 lg:grid-cols-[8fr_7fr]">
        <div className="min-w-0">
          <p className={`text-pretty ${text}`}>Start it. It asks for your OpenRouter key, or uses simulated models without one.</p>
          <CopyCommand command="uv tool install git+https://github.com/sriram369/switchyard" className="mt-4" />
          <CopyCommand command="switchyard start" className="mt-2" />
          <p className={`mt-8 ${text}`}>Then change two lines in your app.</p>
          <pre className="m-0 mt-4 grid gap-y-3 whitespace-pre-wrap font-mono text-[13.5px] leading-6">
            {changedLines().map((l) => (
              <code key={l.before} className="block">
                <DiffLine sign="-">{l.before}</DiffLine>
                <DiffLine sign="+">{l.after}</DiffLine>
              </code>
            ))}
          </pre>
          <p className="mt-6 text-[16px]">
            <Link href="/start" className={`inline-flex items-center gap-1.5 ${link}`}>
              All the ways to run it <ArrowRight size={14} aria-hidden />
            </Link>
          </p>
        </div>
        <div className="min-w-0">
          <p className={text}>Every answer says where it came from. This is a real one:</p>
          <dl className="mt-6 grid gap-7">
            {back.map((b) => (
              <div key={b.header}>
                <dt className="flex flex-wrap items-baseline justify-between gap-x-4 text-[15px] leading-6 text-ink-2">
                  {b.label} <code className="font-mono text-[13px] text-muted">{b.header}</code>
                </dt>
                <dd className="tabular mt-0.5 text-[34px] font-medium leading-[1.15] tracking-[-0.04em] text-ink sm:text-[44px]">{b.value}</dd>
              </div>
            ))}
          </dl>
          {answer.repeat.cache === "hit" && answer.repeat.costUsd === 0 && (
            <p className={`mt-7 ${text}`}>
              The same question again cost $0, because the saved answer came back.{" "}
              <a href={tree(answer.source)} className={link}>
                The recording
              </a>
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function DiffLine({ sign, children }: { sign: "-" | "+"; children: string }) {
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

const LIMITS: { title: string; text: ReactNode }[] = [
  {
    title: "It can’t promise that the work was done",
    text: (
      <>
        When an AI agent says “done”, Switchyard can compare that with what your tools answered. This check is experimental,
        and no test has shown yet that it helps. Picking a better small model may matter more.{" "}
        <Link href="/claim-check" className={link}>
          The claim check
        </Link>
      </>
    ),
  },
  {
    title: "It can’t switch in the middle of an answer",
    text: "If answers arrive piece by piece, the backup can only step in before the first piece. After that, your app gets an error.",
  },
  {
    title: "It is one more server to run",
    text: (
      <>
        If an error now and then is fine, ask the AI company directly. If you only want a backup model,{" "}
        <a href="https://openrouter.ai/docs/guides/routing/model-fallbacks" className={link}>
          OpenRouter
        </a>
        ,{" "}
        <a href="https://docs.litellm.ai/docs/proxy/reliability" className={link}>
          LiteLLM
        </a>{" "}
        and{" "}
        <a href="https://portkey.ai/docs/product/ai-gateway/fallbacks" className={link}>
          Portkey
        </a>{" "}
        have that too.
      </>
    ),
  },
];
