// node --test lib/claim-results.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { checkedResults, resultInWords } from "./claim-results.ts";

const file = () => ({
  ...JSON.parse(readFileSync(new URL("../content/claim-results.json", import.meta.url), "utf8")),
  measured: "2026-01-31",
  source: `https://github.com/sriram369/claimbench/tree/${"a".repeat(40)}/results`,
});
const refused = (change, message) => {
  const f = file();
  change(f);
  assert.throws(() => checkedResults(f), message);
};

test("the numbers in the real file are complete and add up", () => {
  assert.equal(checkedResults(file()).conditions.none.false_claims.all, 65);
});

test("a headline without the count for the other models is refused", () => {
  refused((f) => delete f.conditions.enforce.false_claims.without_weakest, /conditions\.enforce\.false_claims\.without_weakest is not a count/);
  refused((f) => (f.conditions.enforce.false_claims = 46), /enforce\.false_claims\.all is not a count/);
});

test("every missing number is named", () => {
  const f = file();
  f.conditions.read_back.held_back_ended_wrong = null;
  f.models[2].cost_usd = null;
  delete f.saved_reports;
  assert.throws(() => checkedResults(f), (error) => ["conditions.read_back.held_back_ended_wrong", "models.2.cost_usd", "saved_reports.reports"].every((name) => error.message.includes(name)));
});

test("numbers that don't add up are refused", () => {
  refused((f) => (f.models[0].false_claims = 1), /not the sum of the models/);
  refused((f) => (f.conditions.none.false_claims.without_weakest = 47), /not the sum of the other models/);
  refused((f) => (f.conditions.enforce.false_claims.without_weakest = 47), /don't fit together/);
  refused((f) => (f.models[1].runs = 71), /not tasks x tries/);
  refused((f) => (f.saved_reports.named_what_was_missing = 66), /more false claims named/);
});

test("a placeholder, or a link that can change, is refused", () => {
  refused((f) => (f.source = "HELD_OUT_LINK"), /source is not a link to one ClaimBench commit/);
  refused((f) => (f.source = "https://github.com/sriram369/claimbench/blob/main/results"), /source is not/);
  refused((f) => (f.measured = "HELD_OUT_DATE"), /measured is not a date/);
});

test("the words always carry both pairs of numbers", () => {
  const words = resultInWords(checkedResults(file()));
  for (const part of ["from 65 to 46 in 432 runs", "14 of those 19 fewer", "from 48 to 43 in 360 runs", "no improvement is shown"]) assert.ok(words.includes(part), part);
});
