# Fresh-agent test of agents.md, 2026-12-10

**Question:** can a coding agent that has never seen Switchyard set it up from the site's one-line
prompt alone?

**Setup:** an empty git repository containing only a README. A new, non-interactive Claude Code
session (`claude -p`) ran with a clean environment: `PATH`, `HOME`, `USER`, `LOGNAME`,
`TERM` and `OPENROUTER_API_KEY`, and nothing else. It was allowed to use Bash, file edits and
web fetch. The prompt, exactly as the site shows it:

```text
Set up Switchyard in this project: read https://switchyard-llm.vercel.app/agents.md and follow it step by step.
```

**Result:** passed in 8 turns and 2 min 52 s. The agent:
1. installed Switchyard from GitHub;
2. chose the real-model config because the key was present;
3. generated a client key into a gitignored `.env` and checked that git ignores it;
4. started the gateway;
5. sent a request (Haiku 5.5, `miss`, $0.0000033), then the same one again (`hit`, $0).

It skipped the "point your client" step because the project has no OpenAI client yet, which is
correct, and said so.

The transcript is [`transcript.jsonl`](transcript.jsonl) (Claude Code `stream-json`). On 2026-12-27
details of the author's computer and account were trimmed: local paths, the user name, installed
plugins and tools, start-up hooks and usage limits. The agent's steps and results are unchanged.
Before it was committed, it was checked for the OpenRouter key and the generated client key;
neither appears.

## The agent's final report

Switchyard is installed and running with real models. A test request went through, and repeating it came back from the cache at no cost.

**What I did**
- **Install:** made a `.venv` and installed Switchyard from GitHub into it.
- **Config:** `OPENROUTER_API_KEY` is set in your environment, so I used the real-model config. It is in `switchyard.yaml`, which `switchyard check` accepts:
  - `fast`: Claude Haiku 5.5, falling back to Gemini 3.1 Flash Lite, then DeepSeek v3.2
  - `smart`: Claude Sonnet 5.5, falling back to GPT-4.1, then Gemini 3.8 Flash
  - `auto`: picks `fast` or `smart`
- **Client key:** I generated one and saved it as `SWITCHYARD_API_KEYS=app:<key>` in a new `.env`. The project had no `.env` or `.gitignore`, so I added a `.gitignore` covering `.env`, `.venv/` and `switchyard.log`. `git check-ignore .env` confirms git ignores it, and no key is in any tracked file.
- **Gateway:** running in the background on port 8080 (PID 26837), logging to `switchyard.log`. `/healthz` answers `{"status":"ok"}`.

**Test request (model `fast`)**
| | First request | Same request again |
|---|---|---|
| Status | 200 OK | 200 OK |
| Answered by | `openrouter/anthropic/claude-haiku-5.5` | cache |
| Attempts | `claude-haiku-5.5=ok` | none |
| Cache | `miss` | `hit` |
| Cost | $0.00000327 (`provider`) | $0.00000000 (`cache`) |

`/v1/usage?group_by=feature` recorded both requests under `setup-check`.

**Pointing the app at Switchyard:** I skipped this step because there's nothing to change yet. The project is only a README with no OpenAI client. When you add one, set `base_url=os.environ.get("SWITCHYARD_URL", "http://localhost:8080/v1")`, `api_key=os.environ["SWITCHYARD_KEY"]` and `model="fast"` (or `smart` / `auto`). Streaming isn't supported yet; it returns a 400.

**Environment variables**
- **Your app:** `SWITCHYARD_KEY`, which is the part of `SWITCHYARD_API_KEYS` after `app:`. Add `SWITCHYARD_URL` if the gateway isn't on localhost.
- **The gateway:** `OPENROUTER_API_KEY` and `SWITCHYARD_API_KEYS`. The second one comes from `.env`.

**Commands**
- **Start:** `set -a; . ./.env; set +a; .venv/bin/switchyard serve --port 8080`
- **Stop:** `kill 26837`

Nothing is committed; the new files are untracked.
