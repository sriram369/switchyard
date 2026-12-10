# Changelog

Generated from the commit history by [git-cliff](https://git-cliff.org). Do not edit by hand.

## 0.1.0 - 2026-12-10

### Features

- Core gateway with routing, cache, failover, breakers, ledger and shared state (#1)
- Benchmark harness, design doc, and aiohttp for upstream calls (#2)
- Tracing, the public demo endpoint, recorded results, and the router eval (#3)
- **site:** Product site with live demo, benchmark drill-downs, and the agent setup box (#5)
- One-line try-it, PyPI metadata, release workflow and repo templates (#7)
- Hosted demo on in-memory state, with its guarantees stated and the serving instance shown (#17)

### Fixes

- Review findings - timeout failover, usage scoping, per-client limits, bench gate, demo errors (#6)
- Second review round (11 findings), proxy performance, results re-recorded at a pushed commit (#16)
- **deploy:** Build on Vercel's Linux; the local build only gates the deploy (#18)
- **deploy:** Don't apply the gateway's vercel.json to the site (#19)
- **site:** Render demo replies' Markdown safely (#20)

### Maintenance

- Scaffold the llm-switchyard package
- End-to-end tests, full CI, one-command setup, ADRs, and agent setup docs (#4)
- **deploy:** Deploy only committed code, no static exposure, uv.lock, Docker CI, quickstart tabs (#13)
- **deps:** Bump CI actions and Tailwind, hold TS 7, opt-in PyPI publishing (#15)

