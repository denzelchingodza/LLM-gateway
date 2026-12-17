# Decisions

Why each choice was made. Newest at the bottom. Each entry: what was decided, why, and what was rejected.

## 2026-12-13 · Scope: make the missing calls check the star

- **Decided:** keep the core gateway (Phase 1) and make detecting calls that never happened the main feature. Compare honestly with LiteLLM on the same traffic.
- **Why:** a plain gateway mostly repeats LiteLLM, which already does proxying, retries, fallbacks, budgets and cost tracking well. Detecting missing calls is the part existing tools don't focus on, and the part worth learning and showing.
- **Cut for now:** agent permissions and human approval (they belong in the agent layer, not the gateway), and a home-made prompt-injection detector (a research problem; an existing library can be plugged in later).

## 2026-12-13 · The door speaks OpenAI's format at `/v1/chat/completions`

- **Decided:** the main endpoint is exactly `POST /v1/chat/completions`, in OpenAI's request and response format. Labels (feature, user, run, step) travel in headers such as `X-Feature`, `X-Run-Id` and `X-Step`, not in the request body.
- **Why:** the official OpenAI SDK calls that exact path, so apps can switch by changing only the base URL. Keeping labels in headers means every request stays valid OpenAI format.
- **Rejected:** `/v1/chat` (the SDK would not find it).

## 2026-12-13 · How the gateway knows what should have happened

- **Decided:** start with **declared runs**: an app declares a run up front (run ID, job type, the list of expected steps, a deadline), and each call names its run and step. After the deadline, the run is marked complete, incomplete (naming the missing steps), or as having extra undeclared calls.
- **Later:** learn what a normal run looks like from past runs of the same job type (how often each step appears, how many calls are normal, how unusual a run is). That's where the statistics come in.
- **Why steps and not just a count:** a count says 2 calls are missing; steps say which 2.

## 2026-12-13 · Streaming is part of Phase 1

- **Decided:** streaming is Phase 1 step 2, right after the door.
- **Why:** if the claim is that the OpenAI SDK can't tell the gateway apart from OpenAI, `stream=True` must work too. A stream that breaks halfway must be recorded as a failure, never a success.

## 2026-12-13 · Language: Python, with a TypeScript dashboard later

- **Decided:** Python (FastAPI) for the gateway. A small TypeScript dashboard may come later.
- **Why:** a gateway mostly waits on networks, so the language matters less than handling many waits at once, which async Python does. Python is also the main language of AI and ML engineering, has the best tools for the statistics planned later, and keeps the LiteLLM comparison fair (same language).
- **Considered:** Go (lower overhead, classic for proxies; worth it for infrastructure roles, but learning Go and gateways at once doubles the load), Rust (fastest, steep curve, overkill), TypeScript (no advantage here, weaker for the maths).
- **Revisit if:** the LiteLLM comparison shows Python's per-request overhead is a real bottleneck. Then rewriting just the hot path in Go becomes a measured decision.

## 2026-12-13 · Packages and versions

- **Decided:** pin exact versions in `requirements.txt` (FastAPI, Uvicorn) and `requirements-dev.txt` (pytest, httpx2). All were checked to have ready-built packages for Python 3.14 on Apple silicon.
- **httpx2 instead of httpx:** Starlette's test client now warns when the older `httpx` is used and asks for `httpx2` (BSD-3-Clause, maintained by the Pydantic team). Switched so the test run is warning-free.

## 2026-12-13 · httpx2 verified as genuine (not a typosquat)

- **Question (Denzel):** a popular name plus a number is a classic typosquatting trick. Is `httpx2` the real thing?
- **Evidence, checked independently:**
  - The real Starlette package's `testclient.py` imports `httpx2` first and warns when only `httpx` is present.
  - Pydantic's own docs ([httpx2.pydantic.dev](https://httpx2.pydantic.dev/)) describe it as their fork of httpx 0.28.1, with the same public API, and cite Starlette's change (#3291).
  - PyPI release attestations name the publisher as the `publish.yml` workflow in `pydantic/httpx2`, owned by the `pydantic` GitHub organisation: the package was built and uploaded by Pydantic's own CI.
  - Arch Linux and Gentoo package it, with upstream `https://github.com/pydantic/httpx2`.
- **Limit:** the GitHub repo itself wasn't opened directly (no API access from MARA's side); the link is confirmed through PyPI's attestation and the distributions.
- **Decided:** keep `httpx2`, pinned to an exact version.

## 2026-12-13 · Test Python 3.12 to 3.14 in CI

- **Problem:** `pyproject.toml` says Python 3.12 or newer, but CI only tested 3.14.
- **Decided:** test 3.12, 3.13 and 3.14, keeping the minimum at 3.12 so more people can use it.
- **How, and the trap avoided:** a version matrix renames checks to `test (Python 3.12)` and so on, so the required check `tests` would never report and every merge would be blocked. So there are three test jobs plus one final job named `tests` that passes only if all three passed. It runs even when a version fails (`if: always()`), because GitHub counts a skipped required check as passing.

## 2026-12-17 · Change of direction: a LiteLLM add-on, not our own gateway

- **Decided (Denzel):** stop building our own gateway. Build only the part that's new, as an add-on that plugs into LiteLLM. Repo renamed from `LLM-gateway` to `LiteLLM-run-contracts`.
- **Why:**
  - LiteLLM (open source, MIT, about 61k GitHub stars) already does the plumbing (OpenAI-format proxy, streaming, provider adapters, retries, fallbacks, cost tracking) far better than a solo project could.
  - In a real company you rarely build the gateway; you extend the one already running. Reading a large codebase, finding its extension points and adding to it without breaking it is the more realistic skill.
  - The add-on reaches people where they already are.
- **Theme, to keep features coherent:** *run contracts*. An agent declares its steps, order and deadline; the add-on flags what went missing, out of order or stalled. Features that don't fit this line stay out.
- **Checked against LiteLLM before deciding** (code at commit `533ae6b`, docs read 2026-12-17):
  - **Missing steps: kept.** `proxy/hooks/max_iterations_limiter.py` caps calls per session (too many). Nothing checks for too few. Lens Signals use metric thresholds ("at least") or yes/no questions answered by a model, after the fact.
  - **Out-of-order steps: kept.** Nothing found that checks step order deterministically.
  - **Stalled runs: kept.** Lens alert rules can flag slow runs; how they treat a run that never ends wasn't confirmed. Stalls share the deadline timer with missing steps anyway.
  - **Retry double-counting: not a feature.** LiteLLM groups its own retries under one `trace_id`. Agent-side retries are handled by ignoring duplicate steps inside the tracker.
  - **Cut-off streams: dropped.** LiteLLM already records client disconnects (499), upstream aborts and incomplete streams as failures.
  - **Run report: shrunk.** LiteLLM session logs and Lens traces already show timelines. Only the "promised vs happened" view is added.
- **How it plugs in:** a `CustomLogger` callback (runs after every success and failure), its `async_setup_proxy` hook to add a `/runs` endpoint behind LiteLLM key auth, and LiteLLM's existing `x-litellm-session-id` header as the run ID. LiteLLM's iteration limiter is the model for shared state across servers (in-memory plus Redis).
- **Hardest part, named up front:** callbacks only fire when a call happens. A missing step produces no event, so the add-on needs its own background deadline sweeper.
- **Superseded entries above:** the `/v1/chat/completions` door, streaming in Phase 1, and the `X-Run-Id` / `X-Step` headers. LiteLLM provides the door and streaming, and the run ID now travels in `x-litellm-session-id`. The declared-runs idea (run ID, expected steps, deadline; learned normal runs later) carries over unchanged.
- **Still holds:** Python (LiteLLM is Python, so this is now required, not just preferred), pinned versions, CI on 3.12 to 3.14, pass marks before every run.
- **Rejected:** building our own gateway first and adding LiteLLM support later (weeks spent rebuilding what LiteLLM does better), and a loose bag of extra features without a theme.
- **Open risk:** LiteLLM changes daily. The add-on will pin a LiteLLM version, and README claims about what LiteLLM does are rechecked before each release.

## 2026-12-17 · Step 1: how the run tracker judges a run

- **A step at exactly the deadline counts.** Only a time strictly after the deadline is late. A deadline of "within 120 seconds" should include second 120.
- **Verdicts are locked** (Denzel: "lock the door"). Once a run is COMPLETE or INCOMPLETE, it stays that way. A promised step that arrives after an INCOMPLETE verdict is recorded as **late**; it never flips the run to COMPLETE. A deadline that can be quietly undone isn't a deadline.
- **Nothing is dropped.** A repeated step (a retry) is counted once and listed under `repeated`. A step that isn't in the contract is listed under `unexpected`. It doesn't count towards completing the run.
- **The tracker is judged lazily, and swept on a timer.** Every `record` and `check` first judges whether the run is overdue, so a late step can't sneak in on time. A run whose agent went silent makes no calls at all, so `sweep()` exists for a background timer to call (the dead man's switch). Each overdue run is reported by `sweep()` exactly once.
- **The clock is passed in.** The tracker asks a `Clock` for the time and never reads it directly. Tests use `FakeClock` and jump forward instantly; no test depends on real time. `SystemClock` uses wall-clock (Unix) time rather than a monotonic clock, so that several servers can agree on deadlines later. The trade-off: a system clock change could shift deadlines; revisit when runs are shared across servers.
- **In memory, single event loop, for now.** Not thread-safe, and finished runs are kept forever. Both are fine for step 1 and get revisited in step 5 (shared state and expiry).
- **`gateway/` stays until step 2.** Removing the FastAPI skeleton also means changing the requirements, which happens anyway when LiteLLM is added. One swap instead of two.

## 2026-12-17 · Step 2: plugging the tracker into LiteLLM

- **Only a successful call ticks a step off (Denzel: "obviously incomplete").** A failed call is listed under `failed` on the run. If the policy-check call failed, the policy was never checked, so counting it as done would be exactly the silent failure this project exists to catch.
- **Labels use headers LiteLLM already understands**, so the request body stays plain OpenAI format:
  - run ID: `x-litellm-session-id`. Checked against a real LiteLLM 1.114.0 proxy: it arrives in the callback as `litellm_params.metadata.session_id`, and only when the caller sent it (calls without it get an automatic trace ID that isn't a run). The README's earlier plan said it would appear as the payload's `session_id`; in practice that field is empty and the header goes to `trace_id`.
  - step: `x-litellm-tags: step:<name>`. Arrives in `standard_logging_object.request_tags`.
- **`/runs` routes are added through LiteLLM's `async_setup_proxy` hook**, which puts them behind LiteLLM's own key auth (verified: no key gives 401). The same hook starts the sweeper; `async_close_proxy` stops it on shutdown.
- **The add-on must never break an AI call.** Every problem on the call path is caught and logged: an undeclared run, a step label without a run ID, a run ID without a step label (recorded on the run as `(no step label)`), or a bug in our own code. Calls with no labels at all are normal traffic and are ignored quietly. The sweeper catches and logs its own errors and keeps running.
- **Alerts are log warnings for now**, one per incomplete run. Slack or webhooks can come later.
- **Bug found by the integration test, then fixed in the tracker:** `check()` and `record()` judge an overdue run lazily, and `sweep()` only alerted on runs *it* judged. So a run that someone looked up after its deadline became INCOMPLETE without ever raising an alert. Now `sweep()` alerts on every INCOMPLETE run it hasn't alerted on yet, however it got judged. A regression test covers it.
- **Pinned LiteLLM 1.114.0** (`litellm[proxy]`). Its proxy crashes at start-up unless `a2a-sdk` is installed, which is only listed in its heavier `extra-proxy` extra, so `a2a-sdk==1.4.1` is pinned directly. Installs checked on Python 3.12, 3.13 and 3.14.
- **The Phase 0 `gateway/` skeleton and its health test are removed**, and FastAPI and Uvicorn are no longer pinned directly (LiteLLM brings its own).
- **Integration tests use real time, on purpose and with limits.** The deadline is 3 seconds and the sweeper runs every 0.2 seconds, so the real background sweeper is proven to work. Every wait is a poll with a hard limit that ends in `pytest.fail`, never a fixed sleep. Unit tests still never use real time.
