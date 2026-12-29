// The status page of `switchyard start`. Names come from the user's app, so everything is written
// with textContent and never as HTML.
"use strict";

const $ = (id) => document.getElementById(id);
const EVERY_MS = 2000;

function dollars(usd) {
  if (usd === 0) return "$0.00";
  if (usd < 0.000001) return "under $0.000001";
  if (usd < 0.01) return "$" + usd.toFixed(6).replace(/0+$/, "");
  return "$" + usd.toFixed(2);
}

// One answer often costs less than a cent, so it gets three digits that say something.
function price(usd) {
  return usd > 0.000001 && usd < 0.1 ? "$" + usd.toFixed(8).match(/^0\.0*\d{1,3}/)[0].replace(/0+$/, "") : dollars(usd);
}

// Never "100%" or "0%" for a part that isn't all or nothing.
function share(part, whole) {
  if (!part || !whole) return "0%";
  return part >= whole ? "100%" : `${Math.min(99, Math.max(1, Math.round((part / whole) * 100)))}%`;
}

function seconds(ms) {
  if (ms < 1) return "under 1 ms";
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((c) => c !== null));
  return node;
}

// "openrouter/anthropic/claude-haiku-5.5" -> "claude-haiku-5.5"
const short = (target) => target.split("/").pop();

function whoCell(r) {
  if (r.status === 499) return ["Nobody", "The app hung up before the first word."];
  if (r.status !== 200) return [null, r.problem || "The request failed."];
  const notes = [];
  if (r.cache === "hit") notes.push("saved answer");
  const failed = (r.attempts || "").split(", ").filter((a) => a.includes("=error"));
  const skipped = (r.attempts || "").includes("=circuit_open");
  if (failed.length) {
    const names = [...new Set(failed.map((a) => short(a.split("=")[0])))];
    notes.push(`after ${names.join(" and ")} failed`);
  } else if (skipped) notes.push("the first choice was skipped, it keeps failing");
  if (r.cut_off) notes.push("cut off at the length limit (max_tokens)");
  if (r.cached_tokens) notes.push(`${share(r.cached_tokens, r.prompt_tokens)} of the input was cached`);
  if (r.ending === "interrupted") notes.push("broke off in the middle");
  if (r.ending === "client_left") notes.push("the app hung up");
  if (r.feature && r.feature !== "default") notes.push(`for ${r.feature}`);
  return [short(r.target), notes.join(", ")];
}

const CLAIMS = {
  no_conflict_found: ["No conflict found", ""],
  conflict_found: ["Conflict found", "bad"],
  unverifiable: ["Not verifiable", "warn"],
  none: ["No claim", ""],
};

function row(r) {
  const at = new Date(r.at * 1000);
  const [name, note] = whoCell(r);
  const who = el("td", "who", name === null ? el("span", "bad", "No answer") : name);
  if (note) who.append(el("span", "small", note));
  const claim = el("td", r.claim ? "claim" : "claim none");
  if (r.claim) {
    const [label, tone] = CLAIMS[r.claim] || [r.claim, ""];
    claim.append(el("span", tone, label));
    if (r.claim !== "none" && r.claim_reason) {
      claim.append(el("span", "small", r.claim_reason.replaceAll("_", " ")));
    }
  }
  const known = r.cost_usd !== undefined;
  const cost = el("td", "right cost", known ? price(r.cost_usd) : "");
  if (known && r.cost_source === "estimate") cost.append(el("span", "small", "estimated"));
  const time = el("td", "time", at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
  return el("tr", "", time, who, claim, el("td", "right took", seconds(r.latency_ms)), cost);
}

function show(d) {
  $("simulated").hidden = !d.simulated;
  $("address").textContent = d.url;
  $("models").textContent = d.models.join(", ");
  $("version").textContent = `Switchyard ${d.version}`;

  const t = d.today;
  const cap = t.cap_usd;
  $("counted").textContent = dollars(t.counted_usd);
  $("cap").textContent = cap === null ? "no cap" : `of ${dollars(cap)}`;
  $("bar").hidden = cap === null;
  for (const part of ["known", "unknown", "held"]) {
    const usd = t[`${part}_usd`];
    $(part).textContent = dollars(usd);
    $("bar").querySelector(`.${part}`).style.width = cap ? `${Math.min(100, (usd / cap) * 100)}%` : "0";
  }
  $("bar").setAttribute("aria-label", cap === null ? "" : `${dollars(t.counted_usd)} of ${dollars(cap)} is counted`);
  const full = cap !== null && t.known_usd + t.unknown_usd >= cap * 0.98;
  $("cap-help").className = full ? "full" : "muted";
  $("cap-help").textContent = cap === null
    ? "There is no cap. To set one: switchyard cap 5"
    : (full ? "The cap is reached, so new requests are refused. " : "The count starts again at midnight. ") +
      `To change the cap: switchyard cap ${Math.max(5, Math.ceil(cap * 2))}`;

  const s = d.since_start;
  $("answers").textContent = s.answers.toLocaleString();
  $("saved").textContent = s.saved_answers.toLocaleString();
  $("not-spent").textContent = dollars(s.saved_usd);
  $("failed").textContent = s.failed.toLocaleString();
  // The provider's cache of prompts. Writing to it costs a little more, so this can be below zero.
  const { read_tokens: read, of_tokens: of, saved_usd: usd } = s.prompt_cache;
  $("cached").textContent = read === null ? "Not reported" : share(read, of);
  $("cached-label").textContent = "Input at the lower prompt cache price" + (read === null ? "" : `, of ${of.toLocaleString()} tokens`);
  $("cached-usd").textContent = usd === null ? "Not reported" : (usd < 0 ? "\u2212" : "") + price(Math.abs(usd));

  $("empty").hidden = d.recent.length > 0;
  $("table").hidden = d.recent.length === 0;
  $("rows").replaceChildren(...d.recent.map(row));
}

function state(className, text) {
  $("state").className = `state ${className}`;
  if ($("state").lastElementChild.textContent !== text) $("state").lastElementChild.textContent = text;
}

let last = "";
async function refresh() {
  try {
    const response = await fetch("/status/data.json");
    if (!response.ok) throw new Error(response.status);
    const text = await response.text();
    if (text !== last) show(JSON.parse(text)); // Unchanged rows stay, so a selection survives.
    last = text;
    state("on", "Running");
  } catch {
    state("off", last ? "Stopped. These are the last numbers." : "Not running");
  }
}

$("copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("address").textContent);
    $("copy").textContent = "Copied";
  } catch {
    getSelection().selectAllChildren($("address")); // No permission: select it, for Ctrl+C.
    $("copy").textContent = "Selected";
  }
  setTimeout(() => ($("copy").textContent = "Copy"), 1600);
});

refresh();
setInterval(() => document.hidden || refresh(), EVERY_MS);
document.addEventListener("visibilitychange", () => document.hidden || refresh());
