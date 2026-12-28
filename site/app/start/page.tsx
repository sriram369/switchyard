import type { Metadata } from "next";
import { AgentPrompt } from "@/components/agent-prompt";
import { ChangedLines } from "@/components/claims";
import { Frame } from "@/components/frame";
import { Quickstart } from "@/components/quickstart";
import { Section, SectionTitle } from "@/components/section";
import { changedLines } from "@/lib/claims";
import { SITE, tree } from "@/lib/data";

export const metadata: Metadata = { title: "Run it yourself" };

export default function Page() {
  return (
    <Frame>
      {/* Run it */}
      <Section id="run">
        <SectionTitle
          page
          id="run-title"
          lead="Switchyard runs on your computer or your server, with your own key for the AI models."
          rest="On your computer it stops at $1 a day until you change that. Without a key it uses simulated models, for free."
        >
          Run it yourself
        </SectionTitle>
        <Quickstart className="mt-10" />
        <h3 className="mt-10 text-[18px] font-medium leading-6 tracking-[-0.02em] text-ink">
          Then change two lines in your app
        </h3>
        <div className="mt-4">
          <ChangedLines lines={changedLines()} />
        </div>
        <p className="mt-2.5 text-[13.5px] leading-6 text-muted">
          This is all that changes in{" "}
          <a href={tree("examples/existing_app")} className="underline decoration-line-strong underline-offset-2 hover:text-ink">
            a small app that uses OpenAI’s library
          </a>
          . A test runs it before and after. Going back is the same two lines.
        </p>
        <AgentPrompt site={SITE} className="mt-10" />
      </Section>
    </Frame>
  );
}
