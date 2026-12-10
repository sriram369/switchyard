/** Formatting shared by server and client components. Missing values render as an en-dash-free "n/a". */

export const MISSING = "n/a";

export function ms(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return MISSING;
  if (v >= 1000) return `${parseFloat((v / 1000).toFixed(v >= 10000 ? 1 : 2))} s`;
  if (v >= 100) return `${Math.round(v)} ms`;
  return `${v.toFixed(1)} ms`;
}

export function rps(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return MISSING;
  return `${v.toLocaleString("en-US", { maximumFractionDigits: v >= 100 ? 0 : 1 })} req/s`;
}

export function int(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return MISSING;
  return v.toLocaleString("en-US");
}

export function pct(v: number | null | undefined, digits = 1): string {
  if (v == null || Number.isNaN(v)) return MISSING;
  return `${(v * 100).toFixed(digits).replace(/\.0+$/, "")}%`;
}

export function usd(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return MISSING;
  if (v === 0) return "$0";
  if (v >= 1) return `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  if (v < 0.000001) return "under $0.000001";
  // Small amounts keep up to six decimals, without trailing zeros: $0.328, $0.000659, $0.000005
  return `$${v.toFixed(6).replace(/0+$/, "").replace(/\.$/, "")}`;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

export function date(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric", timeZone: "UTC" });
}
