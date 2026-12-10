# Security

Switchyard holds provider keys and spends money on behalf of its clients, so security reports are
taken seriously.

## Reporting

Report vulnerabilities privately through
[GitHub security advisories](https://github.com/sriram369/switchyard/security/advisories/new).
Please don't open a public issue. You'll get an acknowledgement within a few days.

## What counts

- A way to call upstream models without a valid client key, or as another client
- A way to read another client's usage or spend
- A way around the demo or per-client rate limits or spend caps
- Provider keys leaking into responses, logs, traces or results

## Design notes

Client keys are compared in constant time, the gateway refuses to start without keys unless auth
is explicitly off, and the access log and traces never record prompts or replies. See
[ADR 0006](docs/adr/0006-public-demo-protection.md) for how the public demo is protected.
