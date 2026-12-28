import type { Metadata } from "next";
import { Frame } from "@/components/frame";
import { ExtLink, PageHead, Section } from "@/components/section";
import { TrackPiece } from "@/components/track";
import { figure, h3, note, text } from "@/components/type";
import { blob, files, gatewayConfig, routerOptions } from "@/lib/data";
import { prettyModel } from "@/lib/models";

export const metadata: Metadata = { title: "Models" };

const ROUTES: Record<string, string> = {
  fast: "Quick and cheap, for most questions.",
  smart: "Harder questions, at a higher price.",
  best: "The strongest models. It is slow and expensive.",
};

export default function Page() {
  const { targets } = gatewayConfig();
  const routes = [...new Set(targets.map((t) => t.route))];
  return (
    <Frame>
      <PageHead title="Your app picks the model">
        It asks for “fast”, “smart” or “best”. Each name is a list: the first model answers, and the others are its backups.
      </PageHead>

      <Section id="routes">
        <ul className="grid gap-14">
          {routes.map((route) => (
            <li key={route} className="grid gap-x-10 gap-y-6 lg:grid-cols-[240px_1fr]">
              <div>
                <h2 className={`text-[34px] sm:text-[44px] ${figure}`}>{route}</h2>
                <p className="mt-2 text-[16px] leading-6 text-ink-2">{ROUTES[route]}</p>
              </div>
              <ol className="grid grid-cols-3 pt-1">
                {targets
                  .filter((t) => t.route === route)
                  .map((t, i, all) => {
                    const m = prettyModel(t.model);
                    return (
                      <li key={t.model} className="min-w-0">
                        <TrackPiece live={i === 0} end={i === all.length - 1} />
                        <p className="mt-3 text-balance pr-3 text-[16px] font-medium leading-[22px] tracking-[-0.02em] text-ink sm:text-[20px] sm:leading-7">{m.name}</p>
                        <p className={`mt-1 pr-3 ${note}`}>
                          {m.vendor}
                          {t.inputPrice != null && t.outputPrice != null && (
                            <span className="tabular block">
                              ${price(t.inputPrice)} / ${price(t.outputPrice)}
                            </span>
                          )}
                        </p>
                      </li>
                    );
                  })}
              </ol>
            </li>
          ))}
        </ul>
        <p className={`mt-12 max-w-[80ch] ${note}`}>
          The starter setup. Prices are for a million tokens, in and out. A token is a piece of a word. You change all of this in one file.
        </p>
        <p className="mt-3">
          <ExtLink href={blob("docs/adr/0011-starter-models.md")}>Why these models</ExtLink>
        </p>
      </Section>

      <Section id="rules" title="Can a rule pick for you? Not yet." band>
        <RuleTest />
      </Section>

      <div className="h-20 sm:h-28" />
      <Section id="small" title="Try a better small model first">
        <p className={`mt-5 max-w-[66ch] ${text}`}>
          Does a weak small model say “done” when it isn’t? In our first practice run, three weak ones made 8 false claims in 21 reports, and three
          better ones made none in 24. Switching adds less to the bill than a check by a second model would. This is practice data, not proof.
        </p>
        <p className="mt-5">
          <ExtLink href={blob("docs/adr/0014-reviewer.md#for-whom-would-it-be-worth-it")}>The numbers</ExtLink>
        </p>
      </Section>
    </Frame>
  );
}

const price = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(2));

const RULES: Record<string, string> = {
  always_cheap: "Always the cheap one",
  auto: "Our rule from v1",
  kind: "By kind of task",
  always_expensive: "Always the expensive one",
};

/** The rules that we tested, on prompts they had not seen. The rails show the cost, on one scale. */
function RuleTest() {
  const auto = routerOptions?.options.auto?.held_back;
  if (!routerOptions || !auto) throw new Error(`The test of the rules needs ${files.routerOptions}, and it is missing.`);
  const rows = Object.keys(RULES).map((id) => ({ id, ...routerOptions!.options[id].held_back }));
  const tested = Object.keys(routerOptions.options).filter((id) => !id.startsWith("always_")).length;
  const most = Math.max(...rows.map((r) => r.cost_usd));
  return (
    <>
      <p className={`mt-5 max-w-[66ch] ${text}`}>
        A cheap and an expensive real model both answered {routerOptions.prompts} questions. Then we tested {tested} simple rules that choose
        between the two. None did clearly better than always taking the cheap one. Here are two of them.
      </p>
      <table className="mt-12 w-full text-left">
        <thead>
          <tr className="align-bottom text-[14px] leading-5 text-muted">
            <th scope="col" className="pb-4 pr-4 font-normal">Who picks</th>
            <th scope="col" className="pb-4 pr-4 font-normal sm:pr-10">As good as the expensive one</th>
            <th scope="col" className="pb-4 font-normal sm:w-1/2">Cost</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <th scope="row" className={`py-4 pr-4 ${h3} text-[17px]! leading-6! sm:text-[24px]! sm:leading-8!`}>{RULES[r.id]}</th>
              <td className="tabular whitespace-nowrap py-4 pr-4 text-[17px] text-ink sm:pr-10 sm:text-[24px]">
                {r.as_good} <span className="text-muted">of {routerOptions!.prompts}</span>
              </td>
              <td className="py-4">
                <span className="flex items-center gap-4">
                  <span
                    className={`hidden h-[11px] sm:block ${r.id === "always_cheap" ? "bg-accent" : "bg-faint"}`}
                    style={{ width: `calc((100% - 80px) * ${r.cost_usd / most})` }}
                    aria-hidden
                  />
                  <span className="tabular text-[17px] text-ink">${r.cost_usd.toFixed(3)}</span>
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className={`mt-10 max-w-[66ch] ${text}`}>
        Only {routerOptions.need_expensive.count} questions needed the expensive model. Our rule found {auto.found} of them, which random picks do in
        1 of {Math.round(1 / auto.chance)} tries. So it is off, and your app picks. {routerOptions.prompts} short questions are too few to prove that no
        rule can work.
      </p>
      <p className="mt-5 flex flex-wrap gap-x-6 gap-y-2">
        <ExtLink href={blob("docs/adr/0013-no-auto-router.md")}>The whole test</ExtLink>
        <ExtLink href={blob(files.routerOptions)}>The results file</ExtLink>
      </p>
    </>
  );
}
