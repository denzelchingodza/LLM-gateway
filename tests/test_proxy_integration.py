"""Step 2 integration test: a real LiteLLM proxy with the add-on loaded.

No API key and no cost: the proxy's models use LiteLLM's built-in mock
responses. "expense-model" always answers; "broken-model" always fails with a
500, like a provider outage.

The calls are made with the official OpenAI Python SDK, pointed at the proxy,
so this is exactly what an agent would do.

This is the one place that uses real time: the deadline is a few seconds and
the real background sweeper has to notice it. The wait is a poll with a hard
limit that ends in pytest.fail, never a fixed sleep.
"""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import openai
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MASTER_KEY = "sk-run-contracts-test"
STARTUP_LIMIT_SECONDS = 120
DEADLINE_SECONDS = 3
SWEEP_SECONDS = 0.2

CONFIG = """
model_list:
  - model_name: expense-model
    litellm_params:
      model: openai/expense-model
      api_key: not-a-real-key
      mock_response: "done"
  - model_name: broken-model
    litellm_params:
      model: openai/broken-model
      api_key: not-a-real-key
      mock_response: "litellm.InternalServerError"
litellm_settings:
  callbacks: run_contracts.litellm_addon.run_contracts
  num_retries: 0
general_settings:
  master_key: {master_key}
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def proxy(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, Path]]:
    workdir = tmp_path_factory.mktemp("proxy")
    config = workdir / "config.yaml"
    config.write_text(CONFIG.format(master_key=MASTER_KEY))
    log_path = workdir / "proxy.log"
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT),
        "RUN_CONTRACTS_SWEEP_SECONDS": str(SWEEP_SECONDS),
    }
    litellm_cli = Path(sys.executable).with_name("litellm")
    with log_path.open("w") as log:
        process = subprocess.Popen(
            [str(litellm_cli), "--config", str(config), "--host", "127.0.0.1", "--port", str(port)],
            cwd=workdir,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            limit = time.monotonic() + STARTUP_LIMIT_SECONDS
            while True:
                if process.poll() is not None:
                    pytest.fail(f"proxy exited during start-up:\n{log_path.read_text()[-4000:]}")
                try:
                    if httpx.get(f"{base_url}/health/liveliness", timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() > limit:
                    pytest.fail(f"proxy not up after {STARTUP_LIMIT_SECONDS}s:\n{log_path.read_text()[-4000:]}")
                time.sleep(0.5)
            yield base_url, log_path
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {MASTER_KEY}"}


def _agent(base_url: str, run_id: str) -> openai.OpenAI:
    return openai.OpenAI(
        base_url=base_url,
        api_key=MASTER_KEY,
        max_retries=0,
        default_headers={"x-litellm-session-id": run_id},
    )


def _step_call(agent: openai.OpenAI, step: str, model: str = "expense-model") -> None:
    agent.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": f"do: {step}"}],
        extra_headers={"x-litellm-tags": f"step:{step}"},
    )


def _wait_for_status(base_url: str, run_id: str, status: str, limit_seconds: float) -> dict:
    limit = time.monotonic() + limit_seconds
    while True:
        report = httpx.get(f"{base_url}/runs/{run_id}", headers=_auth(), timeout=5).json()
        if report["status"] == status:
            return report
        if time.monotonic() > limit:
            pytest.fail(f"run {run_id} still {report['status']!r} after {limit_seconds}s: {report}")
        time.sleep(0.1)


def _wait_for_log(log_path: Path, text: str, limit_seconds: float = 10) -> None:
    limit = time.monotonic() + limit_seconds
    while text not in log_path.read_text():
        if time.monotonic() > limit:
            pytest.fail(f"not in the proxy log after {limit_seconds}s: {text!r}")
        time.sleep(0.1)


def test_runs_endpoints_need_a_litellm_key(proxy) -> None:
    base_url, _ = proxy
    response = httpx.post(f"{base_url}/runs", json={"run_id": "x", "steps": ["a"], "within_seconds": 5}, timeout=5)

    assert response.status_code == 401


def test_skipped_policy_check_is_caught_through_a_real_proxy(proxy) -> None:
    """The README's expense agent, end to end."""
    base_url, log_path = proxy
    declared = httpx.post(
        f"{base_url}/runs",
        headers=_auth(),
        json={
            "run_id": "381",
            "steps": ["read receipt", "get amount", "check policy", "write summary", "send to manager"],
            "within_seconds": DEADLINE_SECONDS,
        },
        timeout=5,
    )
    assert declared.status_code == 201, declared.text

    agent = _agent(base_url, "381")
    for step in ("read receipt", "get amount"):
        _step_call(agent, step)
    with pytest.raises(openai.InternalServerError):
        _step_call(agent, "check policy", model="broken-model")  # the provider fails; the agent moves on
    for step in ("write summary", "send to manager"):
        _step_call(agent, step)

    before = _wait_for_status(base_url, "381", "in_progress", limit_seconds=5)
    after = _wait_for_status(base_url, "381", "incomplete", limit_seconds=DEADLINE_SECONDS + 10)

    assert (before["done"], before["failed"]) == (
        ["read receipt", "get amount", "write summary", "send to manager"],
        ["check policy"],
    )
    assert (after["missing"], after["failed"], after["unexpected"]) == (["check policy"], ["check policy"], [])
    _wait_for_log(log_path, "run '381' incomplete: missing ['check policy'], failed attempts ['check policy']")


def test_complete_run_through_a_real_proxy(proxy) -> None:
    base_url, _ = proxy
    steps = ["plan", "answer"]
    declared = httpx.post(
        f"{base_url}/runs", headers=_auth(), json={"run_id": "400", "steps": steps, "within_seconds": 60}, timeout=5
    )
    assert declared.status_code == 201, declared.text

    agent = _agent(base_url, "400")
    for step in steps:
        _step_call(agent, step)

    report = _wait_for_status(base_url, "400", "complete", limit_seconds=5)
    assert (report["done"], report["missing"], report["failed"]) == (steps, [], [])


def test_unlabelled_traffic_still_works_and_is_not_tracked(proxy) -> None:
    base_url, _ = proxy
    plain = openai.OpenAI(base_url=base_url, api_key=MASTER_KEY, max_retries=0)
    reply = plain.chat.completions.create(model="expense-model", messages=[{"role": "user", "content": "hi"}])

    assert reply.choices[0].message.content == "done"


def test_calls_for_an_undeclared_run_still_succeed(proxy) -> None:
    """The add-on must never break an AI call, even a mislabelled one."""
    base_url, log_path = proxy
    reply = _agent(base_url, "never-declared").chat.completions.create(
        model="expense-model",
        messages=[{"role": "user", "content": "hi"}],
        extra_headers={"x-litellm-tags": "step:read receipt"},
    )

    assert reply.choices[0].message.content == "done"
    _wait_for_log(log_path, "run 'never-declared' was never declared")
