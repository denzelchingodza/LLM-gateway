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
