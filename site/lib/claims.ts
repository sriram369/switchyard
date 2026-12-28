import "server-only";
import { checkedResults } from "@/lib/claim-results";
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

/* ---------- With and without the check, on real models (ClaimBench's held-out run) ---------- */

export const claimResults = checkedResults(results);

/* ---------- The app before and after (examples/existing_app, run by tests/e2e) ---------- */

/** The lines that change when an existing app moves to Switchyard. */
export function changedLines(): { before: string; after: string }[] {
  const [before, after] = ["before", "after"].map((name) => (read(`examples/existing_app/${name}.py`) ?? "").split("\n"));
  return before.flatMap((line, i) => (line === after[i] ? [] : [{ before: line.trim(), after: after[i].trim() }]));
}
