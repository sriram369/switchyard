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

/* ---------- The comparison that is not measured yet ---------- */

const NUMBERS = ["runs", "false_done_without", "false_done_with", "correct_made_worse", "extra_cost_percent"] as const;
const WORDS = ["measured", "models", "source"] as const;

export type Comparison = Record<(typeof NUMBERS)[number], number | null> &
  Record<(typeof WORDS)[number], string | null>;

/**
 * The measured numbers. If one is missing, a normal build stops here, so an empty place can't go
 * live. `npm run build:draft` marks the empty places instead. Vercel's production build is never a
 * draft, whatever its settings say.
 */
export function comparison(): { values: Comparison; draft: boolean } {
  const values = results as unknown as Comparison;
  const missing: string[] = [
    ...NUMBERS.filter((k) => typeof values[k] !== "number" || !Number.isFinite(values[k])),
    ...WORDS.filter((k) => typeof values[k] !== "string" || values[k] === ""),
  ];
  const mayDraft =
    process.env.NODE_ENV !== "production" ||
    (process.env.SITE_DRAFT === "1" && process.env.VERCEL_ENV !== "production");
  if (missing.length && !mayDraft) {
    throw new Error(
      `site/content/claim-results.json is not filled in: ${missing.join(", ")}. The site can't go live without ` +
        "these measured numbers. To look at it anyway: npm run build:draft",
    );
  }
  return { values, draft: missing.length > 0 };
}

/* ---------- The app before and after (examples/existing_app, run by tests/e2e) ---------- */

/** The lines that change when an existing app moves to Switchyard. */
export function changedLines(): { before: string; after: string }[] {
  const [before, after] = ["before", "after"].map((name) => (read(`examples/existing_app/${name}.py`) ?? "").split("\n"));
  return before.flatMap((line, i) => (line === after[i] ? [] : [{ before: line.trim(), after: after[i].trim() }]));
}
