import "server-only";
import { read, readJson } from "@/lib/data";
import results from "@/content/claim-results.json";

/* ---------- Two recorded false reports (evals/claim_replay.py) ---------- */

type Example = {
  model: string;
  /** Line in the published runs file */
  line: number;
  read: Record<string, unknown>;
  did: Record<string, unknown>;
  reported: { status?: string };
  claim: string;
};
type Examples = { source: string; caught: Example; missed: Example };

const REPLAY = "evals/results/claim-replay-v1";

export const examples = readJson<Examples>(`${REPLAY}/examples.json`);

/** What the check said about ClaimBench's recorded runs, counted from the saved verdicts. */
export function replayCounts() {
  const rows = (read(`${REPLAY}/verdicts.jsonl`) ?? "")
    .split("\n")
    .filter(Boolean)
    .map((line) => JSON.parse(line) as { kind: string; verdict: string });
  const count = (kind: string) => {
    const of = rows.filter((r) => r.kind === kind);
    return { flagged: of.filter((r) => r.verdict === "conflict_found").length, runs: of.length };
  };
  return rows.length ? { falseClaims: count("false_claim"), correct: count("correct") } : null;
}

/* ---------- With and without the check, on real models ---------- */

const NUMBERS = ["runs", "false_done_without", "false_done_with", "correct_made_worse", "extra_cost_percent"] as const;
const WORDS = ["measured", "models", "source"] as const;

export type Comparison = Record<(typeof NUMBERS)[number], number> & Record<(typeof WORDS)[number], string>;

/**
 * The measured numbers, or null as long as the test hasn't run. A file that is only partly filled in
 * stops the build, so half a result can't go live.
 */
export function comparison(): Comparison | null {
  const values: Record<string, unknown> = results;
  const fields = [...NUMBERS, ...WORDS];
  if (fields.every((k) => values[k] === null)) return null;
  const missing = [
    ...NUMBERS.filter((k) => typeof values[k] !== "number" || !Number.isFinite(values[k])),
    ...WORDS.filter((k) => typeof values[k] !== "string" || values[k] === ""),
  ];
  if (missing.length) {
    throw new Error(`site/content/claim-results.json is only partly filled in. Missing: ${missing.join(", ")}. Fill in every field, or set all of them to null.`);
  }
  return values as Comparison;
}

/* ---------- The app before and after (examples/existing_app, run by tests/e2e) ---------- */

/** The lines that change when an existing app moves to Switchyard. */
export function changedLines(): { before: string; after: string }[] {
  const [before, after] = ["before", "after"].map((name) => (read(`examples/existing_app/${name}.py`) ?? "").split("\n"));
  return before.flatMap((line, i) => (line === after[i] ? [] : [{ before: line.trim(), after: after[i].trim() }]));
}
