# Session log

What each working session did, what was decided, and where it stopped.
Newest session at the bottom. Read this first at the start of every session.

## How we work (standing agreements)

- One piece at a time. Say which phase and step we're on.
- Explain each piece simply before building it. Show the maths in code when it comes up (cost, retry backoff, percentiles).
- Pass marks are written down **before** any run. Failures are reported honestly.
- Every piece says how it will be proven to work (test cases, what counts as a pass).
- Error handling is paramount: every failure is reported clearly, nothing fails silently.
- Branches: `feature/...` into `staging`, then `staging` into `main`. PR plus green CI. Tagged releases on `main`.
- Denzel runs git (commit, push) on his Mac. MARA writes and tests the code, never runs git on the Mac, and asks before anything is pushed.
- No `Co-Authored-By` lines in commits.
- Secrets only in `.env` (in `.gitignore`). Never paste keys in chat.
- Public and generic: no code or data from work, ever.
- Free to build: the fake provider for building and tests. Real calls later use a new OpenAI key in its own project with a small spending limit.

## 2026-12-13 · Session 1: the idea, the critique, Phase 0

**The idea**
- Denzel brought a brief for an LLM gateway, shaped with ARIA. MARA critiqued it: worth building as a smaller, sharper version. Plain gateways overlap heavily with LiteLLM; the missing calls check is the part worth making the star.
- Agreed: keep Phase 1, cut agent permissions and the prompt-injection detector for now, fix the endpoint to `/v1/chat/completions`, add a traffic simulator and an honest LiteLLM comparison.
- Agreed: declared runs first (run ID, expected steps, deadline), learned normal runs later. Streaming is Phase 1 step 2.
- Agreed: Python for the gateway, possibly a TypeScript dashboard later. See `docs/decisions.md`.

**Phase 0 · Setup**
- Repo `denzelchingodza/LLM-gateway` (public, MIT, Python `.gitignore` template, which already ignores `.env` and `.venv`). Branches `main` and `staging` created.
- Local: Python 3.14.6 in the project's `.venv` on Denzel's Mac.
- Branch: `feature/phase-0-setup`.
- Pass marks, written before running:
  1. `pytest` passes locally: the app starts and `GET /health` answers.
  2. The same tests pass on GitHub Actions, on a PR into `staging`.
  3. `.env` and `.venv` never appear in the commit.
  4. The README explains what it is, the diagram, the phases, how to run it, and an honest status line.
- Built: `gateway/main.py` (health check only), `tests/test_health.py` (2 tests), `pyproject.toml`, pinned requirements, `.env.example`, README, this log, `docs/decisions.md`, CI workflow.
- MARA's workspace: 2 passed, 0 warnings (after switching the test client's dependency from `httpx` to `httpx2`).

**Phase 0 · Done**
- Denzel ran the tests on his Mac: 2 passed, 0 warnings. `git status` clean (no `.venv`, `.env` or `__pycache__`).
- PR #1 into `staging`: CI 2 passed on Python 3.14.10. One CI warning (old Node.js version in `checkout@v4` and `setup-python@v5`) fixed by moving to `checkout@v5` and `setup-python@v6`; rerun 2 passed, 0 warnings.
- PR #2 `staging` into `main`: CI 2 passed, 0 warnings. Merged.
- Branch protection on `main` and `staging`: PR required, `tests` check required, no bypassing (owner included), no force pushes or deletion. "Require approvals" left off, since a solo owner can't approve their own PR. Denzel confirmed the settings change on GitHub himself.
- All four Phase 0 pass marks met.

**Phase 0 wrap-up (same session), on Denzel's review**
- httpx2 checked for typosquatting: genuine (Pydantic's fork, published by Pydantic's own CI). Evidence in `docs/decisions.md`.
- README updated to "Phase 0 complete" and the checkbox ticked.
- CI now tests Python 3.12, 3.13 and 3.14, with a final `tests` job so the required check still works.
- Pass marks, written before the run: all three Python versions pass; the `tests` check reports on the PR; its log shows it read the combined result of all three versions as `success`.
- Then tag `v0.0.1` on `main`.

**Next (superseded in session 2)**
- Phase 1, step 1: the door. Explain it simply first, then pass marks, then code.

## 2026-12-15 to 2026-12-17 · Session 2: studying LiteLLM, change of direction

**Studying LiteLLM** (before building anything)
- Read LiteLLM's test layout: `unit` (in-process, no network), `integration` (their proxy plus a scripted fake upstream), `e2e` (real providers). A local fake OpenAI server, and record-and-replay of real provider replies that re-records every 24 hours.
- Took their test-writing rules as ours: prove a test can fail (break the code, see red, restore, see green), compute the expected value by hand inside the test, assert the whole value, name tests after what broke.
- Read `litellm/rag/` (ingest and query pipelines) and their evals. Their guardrail benchmark computes precision, recall and F1 but asserts nothing, so a worse filter still passes. Ours will assert pass marks.

**Change of direction** (details and evidence in `docs/decisions.md`)
- LiteLLM already does the gateway plumbing, and its newer features (iteration caps, Lens) come close to our idea. Denzel chose to build an add-on for LiteLLM instead of our own gateway, since extending an existing tool is what real company work looks like.
- Checked 6 candidate features against LiteLLM's code and docs. Kept: missing steps, out-of-order steps, stalled runs. Folded in: duplicate retries, the "promised vs happened" view. Dropped: cut-off streams (LiteLLM already does it).
- Theme: **run contracts**. Repo renamed to `LiteLLM-run-contracts`.
- Branch: `docs/run-contracts-pivot`. Updated the README, this log, `docs/decisions.md` and the project name in `pyproject.toml`. No code changes; the Phase 0 tests still pass unchanged.

**Next (done below)**
- Step 1: the run tracker on its own (declare a run, tick off steps, check the deadline), with a fake clock. Explain it simply first, then pass marks, then code.

**README tidy-up (same session)**
- Denzel asked for no emojis in the docs. The README now uses plain-text diagrams: promised vs happened, the contract checklist, and missing / out of order / stalled side by side.

**Step 1 · The run tracker** (branch `feature/step-1-run-tracker`)
- Explained first: declare, record, check; three states (IN_PROGRESS, COMPLETE, INCOMPLETE); the fake clock. The key question: if an agent goes silent, nothing calls the tracker, so what notices? Denzel: check the time and raise a message, then "lock the door". That became `sweep()` (the deadline sweeper) and locked verdicts.
- Pass marks, written before the code:
  1. All steps before the deadline: COMPLETE
  2. A step missing when the deadline passes: INCOMPLETE, naming exactly that step
  3. A step missing before the deadline: still IN_PROGRESS (no false alarm)
  4. A step at exactly the deadline counts; one second later doesn't
  5. A retried step is counted once
  6. A step not in the contract is reported, not dropped
  7. Each bad request raises its own clear error
  8. No test uses real time
  9. Every test can fail: break the code, see red, restore, see green
- Built: `run_contracts/` (`tracker.py`, `clock.py`, `errors.py`) and `tests/test_tracker.py`. No new packages.
- Result in MARA's workspace: 43 passed (41 new, 2 from Phase 0).
- Pass mark 9, checked by planting 11 bugs one at a time. All 11 turned the tests red: the deadline boundary, the deadline maths, retries counted twice, unexpected steps dropped, late steps undoing the verdict, record not judging first, sweep repeating runs, duplicate run IDs allowed, a zero deadline allowed, the missing list always empty, COMPLETE never set. Restored: 43 passed.

**Step 1 · Done**
- PR #9 into `staging` (43 passed on Python 3.12.16, 3.13.18 and 3.14.10, read from the CI logs), PR #10 into `main`, released as `v0.1.0`.

**Step 2 · Plugging into LiteLLM** (branch `feature/step-2-litellm`)
- Explained first: the front desk (`/runs`), the listener (after every call), the alarm clock (the sweeper), the alert. The golden rule: the add-on must never break an AI call.
- Decision (Denzel): only a successful call ticks a step off; failed attempts are noted.
- Checked LiteLLM 1.114.0 against a real proxy before building: where the run ID and step tags land, that `async_setup_proxy` routes get key auth, that `async_close_proxy` runs on shutdown, and that it installs on Python 3.12 to 3.14. Found that its proxy needs `a2a-sdk` to start.
- Pass marks, written before the code:
  1. A successful labelled call ticks its step; a failed one is noted under `failed` and doesn't
  2. `/runs` declares and reads back runs, with clear 400 / 404 / 409 errors, and needs a LiteLLM key
  3. The background sweeper catches a run that went silent and logs one alert per incomplete run
  4. Nothing on the call path can break an AI call: undeclared runs, missing labels and our own bugs are logged, and the call still succeeds
  5. The README's expense agent works end to end through a real proxy, called with the OpenAI SDK, using mock models (no key, no cost)
  6. Every test can fail: planted bugs are caught
- Built: `run_contracts/litellm_addon.py`, `tracker.record_failure`, `examples/litellm-config.yaml`, `tests/test_litellm_addon.py`, `tests/test_proxy_integration.py`. Removed the Phase 0 `gateway/` skeleton.
- The integration test caught a real bug on its first runs on Python 3.12 and 3.14: looking a run up after its deadline swallowed its alert. Fixed in `sweep()`, with a regression test. Details in `docs/decisions.md`.
- Result in MARA's workspace: 87 passed on Python 3.12, 3.13 and 3.14 (integration tests about 12 seconds, stable over repeated runs). Pass mark 6: 11 bugs planted one at a time, all 11 caught, then restored.

**Next**
- Denzel runs the tests on his Mac, then the PR into `staging` with CI on 3.12 to 3.14.
- Then step 3: out-of-order and stalled runs.
