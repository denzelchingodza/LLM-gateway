# LLM-gateway

An LLM gateway that speaks the OpenAI API format, routes to any provider, records every call, and flags the calls that never happened.

> **Status: Phase 0 complete (v0.0.1).** The project skeleton, tests, CI (Python 3.12, 3.13 and 3.14) and branch protection are in place. There is no gateway yet: the only endpoint is `GET /health`. Next up: Phase 1, the door (`POST /v1/chat/completions`) with a fake provider.

---

## What it is

A single checkpoint that every AI request passes through, so nothing about your AI usage happens out of sight.

**Without a gateway**, every app talks straight to the AI provider and handles its own errors, retries and logging (or doesn't):

```
 App A ───────────────►
 App B ───────────────►   OpenAI
 App C ───────────────►
                     (nobody sees the whole picture)
```

**With a gateway**, apps send requests to the gateway instead, which passes them on and keeps a record:

```
 App A ──┐                         ┌──► OpenAI
 App B ──┼──►  ┌──────────────┐ ───┤
 App C ──┘     │   GATEWAY    │    └──► other providers (later)
               │ records every│
               │ call, names  │
               │ every failure│
               │ and spots    │
               │ missing calls│
               └──────┬───────┘
                      ▼
               one record per call:
               who, model, speed, tokens,
               cost, result, failure reason
```

Apps switch by changing one line: the base URL. The gateway speaks OpenAI's request format, and an adapter per provider translates behind the scenes.

## The problems it solves

1. **Where did the money go?** Every call is recorded with its estimated cost, by feature and by user.
2. **Why did it fail?** Every failure gets a plain category: timeout, rate limited (429), bad or expired key (401), provider down (5xx), input too long, blocked by the provider's safety filter, bad output, or our own spending limit. Nothing fails silently.
3. **Something never happened, and nobody noticed.** This is the main feature. A job promises its steps up front (for example 11 calls). If only 9 arrive before its deadline, nothing "failed", so ordinary logging misses it. The gateway flags the run as incomplete and names the missing steps.
4. **Switching models or providers** happens in one place instead of in every app.

## Roadmap

- [x] **Phase 0, setup:** repo, README, session log, decision log, tests and CI. *Met: the smoke tests passed on GitHub Actions on a PR into `staging` (2 passed, 0 warnings), then on the promote PR into `main`. Tagged `v0.0.1`.*
- [ ] **Phase 1, the core:**
  1. The door: `POST /v1/chat/completions` with a fake provider, a trace ID and one record per call
  2. Streaming, in OpenAI's format (a stream cut halfway is recorded as a failure, never a success)
  3. The OpenAI adapter, retries and the failure categories
  4. Declared runs and the **missing calls check**
  5. A traffic simulator (realistic jobs, planted failures and "forgotten" calls)
  6. An honest comparison with LiteLLM
- [ ] **Phase 2, security:** spending and rate limits, personal-data stripping, logs that never store sensitive data
- [ ] **Phase 3, reliability:** backup provider, pinned model versions, failure alerts
- [ ] **Later:** learning what a normal run looks like from history (instead of only declared runs); evals before switching models; a small TypeScript dashboard

Pass marks are written down **before** each piece is run, and failures are reported honestly here.

## What already exists (and why build this anyway)

[LiteLLM](https://github.com/BerriAI/litellm) (open source, MIT) already does proxying, retries, fallbacks, budgets and cost tracking very well. Hosted options include Portkey, Helicone, Cloudflare AI Gateway and OpenRouter. This project is for learning how gateways work from the inside, and for one feature they don't focus on: detecting calls that should have happened but never did. It will be compared honestly with LiteLLM on the same traffic.

## Running it locally

Requires Python 3.12 or newer. CI tests 3.12, 3.13 and 3.14; developed on 3.14.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

pytest                                   # run the tests
uvicorn gateway.main:app --reload        # start it, then open http://127.0.0.1:8000/health
```

## Project layout

```
LLM-gateway/
├── gateway/              the gateway's code
│   └── main.py           the web app (Phase 0: health check only)
├── tests/                one test file per piece
├── docs/
│   ├── session-log.md    what each session did, and where it stopped
│   └── decisions.md      why each choice was made
├── .github/workflows/    CI: tests on Python 3.12 to 3.14, on every push and pull request
├── .env.example          the settings a .env needs (never commit .env)
└── requirements*.txt     pinned packages
```

## How this repo works

- Branches: `feature/...` into `staging`, then `staging` into `main`. Both are protected: a pull request and the `tests` check are required, nobody can bypass them (the owner included), and force pushes and branch deletion are blocked.
- Releases: each finished phase is tagged on `main` (`v0.0.1` = Phase 0).
- Nothing is pushed until it's proven to work.
- Secrets live only in `.env`, which is in `.gitignore`. Keys never go in code, logs or chat.
- Public and generic: no code or data from any workplace.

## Licence

MIT. See [LICENSE](LICENSE).
