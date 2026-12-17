# LiteLLM-run-contracts

Run contracts for [LiteLLM](https://github.com/BerriAI/litellm): AI agents declare their steps, their order and a deadline, and this add-on flags the steps that went missing, ran out of order, or stalled.

> **Status: step 2 done (plugged into LiteLLM), awaiting release.** Phase 0 (repo, tests, CI on Python 3.12 to 3.14, branch protection) is done and tagged `v0.0.1`. The project then changed direction, from building our own gateway to building an add-on for LiteLLM (see [the decision](docs/decisions.md)). Step 1 (the run tracker) is released as `v0.1.0`. Step 2 plugs it into a real LiteLLM proxy.

---

## The problem

AI agents do their work in steps. Sometimes a step silently doesn't happen: no crash, no error, it just gets skipped.

An expense agent is meant to do 5 steps for every claim. One day a bug makes it skip the policy check:

```
Run 381: expense claim

  promised                  happened
  ──────────────────        ──────────────────────────────
  1. read receipt     ───►  done
  2. get amount       ───►  done
  3. check policy     ───►  (nothing)    <── no error, nothing logged
  4. write summary    ───►  done
  5. send to manager  ───►  done

  What the logs see:     4 calls, 4 successes, 0 errors
  What really happened:  step 3 never ran
```

Every call that did happen succeeded, so every dashboard is green. The manager approves an out-of-policy claim, and nobody finds out until an audit.

Logs record what happened. They can't show what didn't happen, because a skipped step leaves nothing to log.

## How it works

A run contract is a to-do list that checks itself.

1. **Before starting**, the agent declares the run: *"run 381: these 5 steps, in this order, done within 2 minutes."*
2. **As it works**, every AI call it makes is ticked off against the list.
3. **When the deadline passes**, anything still open is flagged.

```
Run 381 contract                      deadline: 2 minutes
  [x] read receipt
  [x] get amount
  [ ] check policy      <── still open when the deadline passes
  [x] write summary
  [x] send to manager

  Result: INCOMPLETE, missing "check policy"
```

It catches three kinds of silent failure:

```
MISSING
  promised:  read ─► amount ─► policy ─► summary ─► send
  happened:  read ─► amount ─► ······ ─► summary ─► send
                               ^ "policy" never arrived

OUT OF ORDER
  promised:  read ─► amount ─► policy ─► summary ─► send
  happened:  read ─► amount ─► summary ─► policy ─► send
                               ^ "summary" ran before "policy"

STALLED
  promised:  read ─► amount ─► policy ─► summary ─► send
  happened:  read ─► amount ─► (silence until the deadline)
                               ^ the run went quiet after step 2
```

This is the "dead man's switch" idea from infrastructure monitoring (an alert fires when an expected signal *doesn't* arrive), applied to each step of an agent run.

## Where it lives

LiteLLM is an open-source gateway that already sits between apps and AI providers. This project doesn't rebuild it. It plugs into it.

```
Agent
  │ 1. declare the run:  POST /runs  (steps, order, deadline)
  │ 2. every call carries its run ID and step name
  ▼
LiteLLM proxy ─────────────────────────► OpenAI, Anthropic, ...
  │
  └── run contracts (this add-on)
        ├── /runs endpoint        where agents declare their runs
        ├── step tracker          ticks off each call as it goes through
        ├── deadline sweeper      wakes up on a timer and checks overdue runs
        └── alerts                missing, out of order, stalled
```

How it hooks in, using LiteLLM's own extension points:

- **Custom callback:** LiteLLM calls the add-on after every request (success or failure), so it can tick off steps.
- **Own API route:** LiteLLM lets an add-on register endpoints at start-up, behind LiteLLM's key auth. That's where `/runs` lives.
- **Run ID:** reuses LiteLLM's existing `x-litellm-session-id` header, so runs line up with LiteLLM's own logs.
- **Deadline sweeper:** callbacks only fire when a call *happens*. Nothing fires when a call doesn't, so the add-on runs its own background timer. This is the core engineering problem of the project.

## What LiteLLM already does, and what this adds

Checked against LiteLLM's code and docs on 2026-12-17 (commit `533ae6b`). LiteLLM changes daily, so claims are rechecked against a pinned version before each release.

- **Too many calls** is covered: LiteLLM's iteration limiter caps the number of calls per session. This project covers the opposite direction: **too few**.
- **LiteLLM Lens** (part of LiteLLM Enterprise) analyses agent traces with AI reviewers and flags runs by metric thresholds or yes/no questions answered by a model. Run contracts are deterministic rules, checked live: the same input always gives the same answer, with no model in the loop.
- **Retries** are grouped by LiteLLM under one trace ID. Retries the agent makes itself are new requests, so the step tracker ignores duplicate steps rather than counting them twice.
- **Cut-off streams** are already recorded as failures by LiteLLM (client disconnects, upstream aborts, incomplete streams), so this project doesn't duplicate that.
- **Run timelines** already exist in LiteLLM's session logs and Lens traces. This project only adds the missing view: *promised vs happened*.

## Roadmap

- [x] **Phase 0, setup:** repo, README, session log, decision log, tests, CI and branch protection. *Met: tests passed on Python 3.12, 3.13 and 3.14 on GitHub Actions, through PRs into `staging` and then `main`. Tagged `v0.0.1`.*
- [x] **Step 1, the run tracker on its own:** declare a run, tick off steps, check it against its deadline. Pure Python, no LiteLLM yet. Tests use a fake clock, so no test depends on real time. *Met: all 9 pass marks, 43 tests on Python 3.12 to 3.14, 11 of 11 planted bugs caught. Tagged `v0.1.0`.*
- [ ] **Step 2, plug into LiteLLM:** the callback and the `/runs` endpoint. Tested with LiteLLM's built-in mock responses, so no API key or spend is needed. *Built and tested; awaiting CI and release.*
- [ ] **Step 3, out-of-order and stalled runs.**
- [ ] **Step 4, simulator and evaluation:** fake agents that skip, reorder and abandon steps on purpose, scored with precision and recall against pass marks written before the run.
- [ ] **Step 5, multiple servers and release:** shared state (Redis) so it works across several LiteLLM instances, an honest comparison write-up, and possibly offering a feature to LiteLLM itself.
- [ ] **Later:** learning what a normal run looks like from history, so agents don't have to declare every run.

## How it's tested

- **Unit tests:** each piece on its own, in-process, with a fake clock. Run on every push.
- **Integration tests:** a real LiteLLM proxy with the add-on loaded, mock responses instead of a real provider, called with the official OpenAI SDK. Run on every push.
- **Evaluation:** the simulator plants known failures, so the right answer is known for every run. The detector is scored like a classifier:
  - **Precision:** of the runs it flagged, how many really had a problem.
  - **Recall:** of the runs that really had a problem, how many it flagged.
- Pass marks (for example "recall at least 0.95") are written **before** each run and enforced with assertions, so a worse detector fails CI instead of just printing a lower number.

## Running it locally

Requires Python 3.12 or newer. CI tests 3.12, 3.13 and 3.14; developed on 3.14.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

pytest                                                   # unit tests, plus a real LiteLLM proxy with mock models
PYTHONPATH=. litellm --config examples/litellm-config.yaml   # start a proxy with run contracts loaded
```

LiteLLM is pinned to `1.114.0`. The example config uses a mock model, so it needs no API key.

## Using it from an agent

Declare the run first, then label every AI call with its run and step. Both labels are headers LiteLLM already understands, so the request body stays plain OpenAI format.

```
POST /runs                                  (needs a LiteLLM key, like any proxy route)
{"run_id": "381",
 "steps": ["read receipt", "get amount", "check policy", "write summary", "send to manager"],
 "within_seconds": 120}

then every AI call carries:
  x-litellm-session-id: 381                 which run
  x-litellm-tags: step:check policy         which step

and at any time:
GET /runs/381                               promised vs happened
```

With the OpenAI Python SDK, that's `default_headers={"x-litellm-session-id": "381"}` on the client and `extra_headers={"x-litellm-tags": "step:check policy"}` on each call.

What counts:

- Only a **successful** call ticks its step off. A failed call is listed under `failed`: the step was tried, but it didn't happen.
- Every few seconds (`RUN_CONTRACTS_SWEEP_SECONDS`, default 5) a background sweeper checks deadlines and logs one warning per run that went incomplete, for example: `run '381' incomplete: missing ['check policy'], failed attempts ['check policy']`.
- The add-on never breaks an AI call. A call for an undeclared run, or one with no step label, still goes through; the problem is logged.

## Project layout

```
LiteLLM-run-contracts/
├── run_contracts/
│   ├── tracker.py        the tracker (step 1): declare, record, check, sweep
│   ├── litellm_addon.py  the LiteLLM add-on (step 2): /runs, the listener, the sweeper
│   ├── clock.py          real clock, and the fake clock tests use
│   └── errors.py         one named error per kind of bad request
├── examples/
│   └── litellm-config.yaml   a proxy config with the add-on loaded and a mock model
├── tests/                one test file per piece, plus a real-proxy integration test
├── docs/
│   ├── session-log.md    what each session did, and where it stopped
│   └── decisions.md      why each choice was made
├── .github/workflows/    CI: tests on Python 3.12 to 3.14, on every push and pull request
├── .env.example          the settings a .env needs (never commit .env)
└── requirements*.txt     pinned packages (LiteLLM 1.114.0)
```

## How this repo works

- Branches: `feature/...` (or `docs/...`) into `staging`, then `staging` into `main`. Both are protected: a pull request and the `tests` check are required, nobody can bypass them (the owner included), and force pushes and branch deletion are blocked.
- Releases: each finished step is tagged on `main` (`v0.0.1` = Phase 0).
- Nothing is pushed until it's proven to work.
- Secrets live only in `.env`, which is in `.gitignore`. Keys never go in code, logs or chat.
- Public and generic: no code or data from any workplace.

## Licence

MIT. See [LICENSE](LICENSE). LiteLLM is a separate project by BerriAI, also MIT outside its `enterprise/` folder; this add-on uses only its open-source parts.
