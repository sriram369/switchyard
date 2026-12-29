# 0007. No hosted demo: replay recordings, and users bring their own key

Date: 2026-12-27. Status: accepted. Supersedes [0006](0006-public-demo-protection.md).

## Context

The website let anonymous visitors call real models through a hosted gateway on the author's own
provider key. ADR 0006 limited what that could cost, but on serverless instances without shared
state the limits held per instance, so the real ceiling was the provider key's own limit. The demo
also needed a public endpoint, CORS, IP limits, a budget and fault injection in the request path.
None of that serves someone who runs the gateway.

ADR 0006 argued that canned responses would prove nothing. That is true of invented responses. It is
not true of recordings of real requests whose raw data and reproducing command are in the repository.

## Options

1. **Keep the hosted demo, with tighter limits.** Visitors still spend the author's money.
2. **Ask visitors for their own key on the website.** They would hand a secret to a site they have
   no reason to trust.
3. **Replay recorded requests, and make running it locally easy.**

## Decision

Option 3.

- `/demo/chat`, `/demo/stats`, the `demo` config section, fault injection in the engine and the
  hosted gateway's config are removed. A config that still has a `demo:` section fails validation,
  because unknown keys are rejected. The code is kept in the `v0.1.0` tag
  ([where to find it](../v1-to-v2.md#where-the-hosted-demo-went)).
- The site replays requests read at build time from committed result files: a frozen model and a
  repeated question from the benchmarks (simulated models), and one real answer from the router eval
  (Claude Haiku 5.5, provider-billed cost). Each replay shows its date, its commit and whether the
  model was real or simulated, and says it is not live.
- Anyone who wants to send their own request runs the gateway: `switchyard serve --mock` needs no
  key, and real models use the user's own.

## Consequences

- Visitors cannot spend anyone's money, and there is no public endpoint to abuse.
- A visitor cannot type their own question on the site. The recordings show what happened once, not
  what would happen now.
- The recorded failover uses simulated models. A recording with real models needs a paid run.
- `auth.client_limits` stays: a daily budget per client key is useful to anyone running a gateway.
