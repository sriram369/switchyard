import type { Metadata } from "next";
import type { ReactNode } from "react";
import { RuleTestCard } from "@/components/feature-cards";
import { Frame } from "@/components/frame";
import { Section, SectionTitle } from "@/components/section";
import { gatewayConfig, routerOptions } from "@/lib/data";
import { prettyModel } from "@/lib/models";

export const metadata: Metadata = { title: "Models" };

export default function Page() {
  const cfg = gatewayConfig();

  return (
    <Frame>
      <Section id="models">
        <SectionTitle page id="models-title" lead="Which models Switchyard asks, in which order, and why it doesn’t pick for you.">
          Models
        </SectionTitle>
        <div className="mt-10 border-y border-line">
          <Part
            title="Choosing a model"
            lead="Your app names a route, such as fast or smart, and gets that list of models in order."
            rest={routerVerdict()}
          >
            <RuleTestCard result={routerOptions} />
          </Part>
        </div>
        <h3 className="mt-12 text-[14px] leading-6 text-ink">
          The models in the starter setup <span className="text-muted">(edit one file to change them)</span>
        </h3>
        <ul className="mt-4 grid grid-cols-2 gap-px border border-line bg-line sm:grid-cols-3">
          {cfg.targets.map((t) => {
            const m = prettyModel(t.model);
            return (
              <li key={`${t.route}-${t.model}`} className="bg-surface px-4 py-3.5 sm:px-5">
                <span className="block text-[15px] font-medium tracking-[-0.01em] text-ink">{m.name}</span>
                <span className="mt-0.5 block text-[12.5px] text-muted">
                  {m.vendor}, {t.route}
                </span>
              </li>
            );
          })}
        </ul>
      </Section>
    </Frame>
  );
}

/** One part of the gateway: what it does on the left, the real shape of its output on the right. */
function Part({ title, lead, rest, children }: { title: string; lead: string; rest: string; children: ReactNode }) {
  return (
    <section className="grid gap-6 py-8 sm:grid-cols-[1fr_400px] sm:items-start sm:gap-8 sm:py-10">
      <div>
        <h3 className="text-[18px] font-medium leading-6 tracking-[-0.02em] text-ink">{title}</h3>
        <p className="mt-2.5 text-[14.5px] leading-6 text-ink">
          {lead} <span className="text-muted">{rest}</span>
        </p>
      </div>
      {children}
    </section>
  );
}

/** What the test of the rules found, as counts, so that a negative result reads as one. */
function routerVerdict(): string {
  const auto = routerOptions?.options.auto?.held_back;
  if (!routerOptions || !auto) return "";
  return `We also tested if a simple rule can pick for you. It can’t yet: our rule found ${auto.found} of the ${routerOptions.need_expensive.count} questions that needed the expensive model, which random picks do in 1 of ${Math.round(1 / auto.chance)} tries. So it is off.`;
}
