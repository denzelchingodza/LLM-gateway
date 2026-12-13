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

**Next**
- Denzel runs the tests on his Mac, adds the CI file, commits and pushes the branch, then the PR into `staging`.
- Turn on branch protection for `main` and `staging` once the CI check exists.
- Then Phase 1, step 1: the door.
