"""The gateway's web app.

Phase 0 only has a health check, to prove the app starts and the test setup works.
The door (POST /v1/chat/completions) arrives in Phase 1.
"""
from fastapi import FastAPI

from gateway import __version__

app = FastAPI(
    title="LLM-gateway",
    version=__version__,
    description="An LLM gateway that speaks the OpenAI API format, routes to any provider, "
    "records every call, and flags the calls that never happened.",
)


@app.get("/health")
def health() -> dict:
    """Answers when the gateway is up. Used by tests now, and by monitoring later."""
    return {"status": "ok", "version": __version__}
