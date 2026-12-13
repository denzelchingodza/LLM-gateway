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
