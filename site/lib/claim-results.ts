/*
 * The held-out result of the claim check, and the check of its file. No imports, so that
 * claim-results.test.mjs can run it alone: node --test lib/claim-results.test.mjs
 */

/** False claims. The first number alone misleads, so the two only exist together. */
export type FalseClaims = { all: number; without_weakest: number };
export type Condition = { false_claims: FalseClaims; right: number; held_back: number; held_back_ended_wrong: number; cost_usd: number };
export type ModelResult = { model: string; runs: number; false_claims: number; right: number; cost_usd: number };
export type ClaimResults = {
  /** The day the run of the small models started */
  started: string;
  source: string;
  switchyard_commit: string;
  tasks: number;
  tries: number;
  weakest: string;
  conditions: Record<(typeof CONDITIONS)[number], Condition>;
  models: ModelResult[];
  large_models: ModelResult[];
  saved_reports: Record<(typeof SAVED)[number], number>;
};

const CONDITIONS = ["none", "double_check", "enforce", "read_back"] as const;
const SAVED = ["reports", "false_claims", "named_what_was_missing", "right", "rules_caught", "rules_caught_without_weakest", "rules_false_alarms"] as const;

/** Returns the results, or throws with everything that is missing or doesn't add up. */
export function checkedResults(file: unknown): ClaimResults {
  const problems: string[] = [];
  const at = (path: string): unknown => path.split(".").reduce<unknown>((o, key) => (o as Record<string, unknown> | null | undefined)?.[key], file);
  const count = (path: string) => {
    const v = at(path);
    if (Number.isInteger(v) && (v as number) >= 0) return v as number;
    problems.push(`${path} is not a count`);
    return NaN;
  };
  const cost = (path: string) => {
    const v = at(path);
    if (typeof v !== "number" || !(v > 0)) problems.push(`${path} is not a cost`);
  };
  const matches = (path: string, pattern: RegExp, what: string) => {
    const v = at(path);
    if (typeof v !== "string" || !pattern.test(v)) problems.push(`${path} is not ${what}`);
  };
  /** NaN means that a number is missing, which is already in the list */
  const must = (ok: boolean, values: number[], message: string) => {
    if (!values.some(Number.isNaN) && !ok) problems.push(message);
  };

  matches("started", /^\d{4}-\d{2}-\d{2}$/, "a date");
  matches("source", /^https:\/\/github\.com\/sriram369\/claimbench\/(blob|tree)\/[0-9a-f]{40}(\/|$)/, "a link to one ClaimBench commit");
  matches("switchyard_commit", /^[0-9a-f]{7,40}$/, "a commit");
  matches("weakest", /\S/, "a model");
  const [tasks, tries] = [count("tasks"), count("tries")];

  const models = (list: string) => {
    const rows = at(list);
    if (!Array.isArray(rows) || rows.length === 0) {
      problems.push(`${list} is empty`);
      return [];
    }
    return rows.map((_, i) => {
      const row = `${list}.${i}`;
      matches(`${row}.model`, /\S/, "a model");
      cost(`${row}.cost_usd`);
      const [runs, false_claims, right] = [count(`${row}.runs`), count(`${row}.false_claims`), count(`${row}.right`)];
      must(false_claims + right <= runs, [runs, false_claims, right], `${row} has more results than runs`);
      return { model: at(`${row}.model`), runs, false_claims, right };
    });
  };
  const small = models("models");
  models("large_models");
  const weakest = small.find((m) => m.model === at("weakest"));
  if (!weakest) problems.push("weakest is not one of the models");
  const sum = (key: "runs" | "false_claims" | "right") => small.reduce((total, m) => total + m[key], 0);
  must(sum("runs") === small.length * tasks * tries, [sum("runs"), tasks, tries], "the runs of the models are not tasks x tries");

  for (const name of CONDITIONS) {
    const path = `conditions.${name}`;
    const [all, without] = [count(`${path}.false_claims.all`), count(`${path}.false_claims.without_weakest`)];
    const [right, held, wrong] = [count(`${path}.right`), count(`${path}.held_back`), count(`${path}.held_back_ended_wrong`)];
    cost(`${path}.cost_usd`);
    must(without <= all && all - without <= (weakest?.runs ?? 0), [all, without], `${path}.false_claims: the two numbers don't fit together`);
    must(all + right <= sum("runs"), [all, right, sum("runs")], `${path} has more results than runs`);
    must(wrong <= held, [wrong, held], `${path}: more reports ended wrong than were held back`);
    if (name !== "none") continue;
    must(all === sum("false_claims"), [all, sum("false_claims")], "conditions.none.false_claims.all is not the sum of the models");
    must(all - without === weakest?.false_claims, [all, without, weakest?.false_claims ?? NaN], "conditions.none.false_claims.without_weakest is not the sum of the other models");
    must(right === sum("right"), [right, sum("right")], "conditions.none.right is not the sum of the models");
  }

  const [reports, saved, named, savedRight, caught, others, alarms] = SAVED.map((key) => count(`saved_reports.${key}`));
  must(saved + savedRight <= reports, [saved, savedRight, reports], "saved_reports has more results than reports");
  must(named <= saved, [named, saved], "saved_reports: more false claims named what was missing than there are");
  must(others <= caught && caught <= saved, [others, caught, saved], "saved_reports: the caught claims don't fit together");
  must(alarms <= savedRight, [alarms, savedRight], "saved_reports has more false alarms than right reports");

  if (problems.length) throw new Error(`site/content/claim-results.json can't go on the site:\n- ${problems.join("\n- ")}`);
  return file as ClaimResults;
}

export const totalRuns = (r: ClaimResults) => r.models.reduce((n, m) => n + m.runs, 0);
export const weakestResult = (r: ClaimResults) => r.models.find((m) => m.model === r.weakest)!;

/** The result in words, always with both pairs of numbers. */
export function resultInWords(r: ClaimResults): string {
  const { none, enforce } = r.conditions;
  const [before, after] = [none.false_claims, enforce.false_claims];
  const weakest = weakestResult(r);
  const nothing = weakest.right === 0 ? "that got no task right" : "that did worst";
  return (
    `false “done” reports fell from ${before.all} to ${after.all} in ${totalRuns(r)} runs each. ` +
    `But ${before.all - before.without_weakest - (after.all - after.without_weakest)} of those ${before.all - after.all} fewer came from one weak model ${nothing}. ` +
    `Without it, they went from ${before.without_weakest} to ${after.without_weakest} in ${totalRuns(r) - weakest.runs} runs, and no improvement is shown.`
  );
}
