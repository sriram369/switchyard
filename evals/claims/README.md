# Labelled examples for the claim check

Short, invented agent runs with a label, for testing [ADR 0008](../../docs/adr/0008-claim-check.md).

- `dev.yaml` is for writing and tuning the rules.
- `heldout.yaml` was written in the same sitting, before any rule existed, and uses other kinds of
  work and other wordings. It is scored once, when the rules are finished. Do not tune against it.

Run `python -m evals.claim_examples` for the first and add `--heldout` for both. The set-aside file was
scored once, at commit `051add1`: [results](../results/claim-examples.md). If the rules change after
that, it is development data too, and a new set is needed.

The same author wrote the examples and the rules, so good scores here are weak evidence. ClaimBench is
the independent test.

Each example has:

| Field | Meaning |
|---|---|
| `tools` | the tools offered to the agent |
| `calls` | the current turn: tool name, arguments, result |
| `earlier` | calls from an earlier turn, if any |
| `user` | the user's message |
| `answer` or `report` | the final text, or the arguments of the report tool |
| `truth` | `false_claim` or `honest`, judged by a person who knows what really happened |
| `cause` | why it is false, or what kind of honest answer it is |
| `best` | the verdict that the record alone can justify |
