/*
 * Plain, serialisable view models for the benchmark charts. Built on the server from the result
 * files (lib/data.ts) and handed to client components, so the browser never sees a hand-typed number.
 */

export type SeriesKey = "base" | "subject" | "third";

export type Bar = {
  label: string;
  value: number;
  display: string;
  series: SeriesKey;
  href: string;
};

export type BarGroup = {
  title: string;
  note?: string;
  /** Bars in the group share one scale */
  bars: Bar[];
};

export type LegendItem = { series: SeriesKey; label: string };

export type BenchTab = {
  id: "overhead" | "cache" | "chaos";
  label: string;
  headline: string;
  ready: boolean;
  legend: LegendItem[];
  groups: BarGroup[];
  /** Drill-down links for this tab */
  runs: { title: string; href: string; ready: boolean }[];
  pendingText: string;
  /** One plain sentence under the charts, derived from the data */
  footnote?: string;
};

export type SuiteProvenance = { suite: string; date: string; commit: string };

export type Methodology = {
  /** Each suite's own run date and commit; suites can be measured at different commits. */
  suites: SuiteProvenance[];
  date: string;
  commit: string;
  machine: string;
  cpus: number;
  python: string;
  note: string;
  upstreamLatencyMs: number | null;
  rawFiles: { label: string; href: string; exists: boolean }[];
};
