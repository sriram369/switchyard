/** Shapes shared by the build-time reader (replays.ts) and the client view. */

export type ReplayStep = {
  name: string;
  /** The gateway's own id for what answered, e.g. "primary/small-a" */
  id: string;
  note: string;
  startMs: number;
  ms: number;
  tone: "ok" | "failed" | "skipped" | "saved";
};

export type ReplayRun = { title: string; steps: ReplayStep[]; totalMs: number; costUsd: number; reply?: string };

export type Replay = {
  id: string;
  label: string;
  summary: string;
  question?: string;
  models: "real" | "simulated";
  recorded: string;
  commit: string;
  source: { href: string; label: string };
  runs: ReplayRun[];
};
