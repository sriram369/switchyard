import type { Metadata } from "next";
import { ChangedLines } from "@/components/changed-lines";
import { CopyCommand } from "@/components/copy-command";
import { Frame } from "@/components/frame";
import { ExtLink, PageHead, Section } from "@/components/section";
import { Stops } from "@/components/track";
import { link, text } from "@/components/type";
import { changedLines } from "@/lib/claims";
import { GITHUB, SITE, tree } from "@/lib/data";

export const metadata: Metadata = { title: "Run it yourself" };

const ASK = `curl -i localhost:8080/v1/chat/completions -H 'content-type: application/json' -d '{"model":"fast","temperature":0,"messages":[{"role":"user","content":"hi"}]}'`;

export default function Page() {
  return (
    <Frame>
      <PageHead title="Run it yourself">
        Switchyard runs on your computer or your server, with your own key for the AI models. On your computer it stops at $1 a day until you
        change that.
      </PageHead>

      <Section id="run">
        <div className="max-w-[840px]">
          <Stops
            items={[
              {
                title: "Start it",
                body: (
                  <>
                    <CopyCommand command={"uv tool install git+https://github.com/sriram369/switchyard\nswitchyard start"} className="mt-4" />
                    <p className={`mt-4 ${text}`}>
                      You need{" "}
                      <a href="https://docs.astral.sh/uv/" className={link}>
                        uv
                      </a>
                      , a free Python tool. Switchyard asks for your OpenRouter key and keeps it in your computer’s keychain. No key? Press Enter for
                      simulated models, for free. Ctrl+C stops it.
                    </p>
                  </>
                ),
              },
              {
                title: "Ask it something",
                body: (
                  <>
                    <CopyCommand command={ASK} className="mt-4" />
                    <p className={`mt-4 ${text}`}>
                      In a second terminal. Lines that start with x-switchyard say which model answered and what it cost. Send it twice to see a saved
                      answer. With simulated models, change “hi” a few times to see one fail and the backup answer.
                    </p>
                  </>
                ),
              },
              {
                title: "Change two lines in your app",
                body: (
                  <>
                    <ChangedLines lines={changedLines()} className="mt-4" />
                    <p className={`mt-4 ${text}`}>
                      This is all that changes in{" "}
                      <a href={tree("examples/existing_app")} className={link}>
                        a small app that uses OpenAI’s library
                      </a>
                      . A test runs it before and after. Going back is the same two lines.
                    </p>
                  </>
                ),
              },
            ]}
          />
        </div>
      </Section>

      <Section id="agent" title="Or let your coding tool do it" band>
        <div className="max-w-[840px]">
          <p className={`mt-5 ${text}`}>
            Paste this into Claude Code, Cursor or Codex. It installs Switchyard, writes the settings, changes your app and checks it with a real
            question.
          </p>
          <CopyCommand
            sign=">"
            label="prompt"
            command={`Set up Switchyard in this project: read ${SITE}/agents.md and follow it step by step.`}
            className="mt-6 bg-page"
          />
          <p className="mt-6 flex flex-wrap gap-x-6 gap-y-2">
            <ExtLink href={tree("docs/evidence/fresh-agent-2026-12-10")}>A recording of Claude Code doing it</ExtLink>
            <ExtLink href={`${GITHUB}#run-it-on-a-server`}>Run it on a server</ExtLink>
          </p>
        </div>
      </Section>
    </Frame>
  );
}
