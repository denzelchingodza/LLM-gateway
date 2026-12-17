"""Step 2 unit tests: the add-on's pieces, without starting a LiteLLM proxy.

The listener is fed events shaped like the ones LiteLLM 1.114.0 sends (checked
against a real proxy: the run ID arrives in litellm_params.metadata.session_id,
the step in standard_logging_object.request_tags). The real proxy is exercised
in test_proxy_integration.py.
"""

import asyncio
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from run_contracts import FakeClock, RunTracker, Status
from run_contracts.litellm_addon import (
    DEFAULT_SWEEP_SECONDS,
    UNLABELLED_STEP,
    RunContractsCallback,
    labels_from_call,
    sweep_seconds_from_env,
)

EXPENSE_STEPS = ["read receipt", "get amount", "check policy", "write summary", "send to manager"]


def call_event(run_id: str | None = "381", tags: list[str] | None = None) -> dict:
    """A finished-call event, shaped like LiteLLM's."""
    metadata = {} if run_id is None else {"session_id": run_id, "trace_id": run_id}
    return {
        "litellm_params": {"metadata": metadata},
        "standard_logging_object": {"request_tags": (tags or []) + ["User-Agent: OpenAI/Python"]},
    }


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(start=1_000.0)


@pytest.fixture
def addon(clock: FakeClock) -> RunContractsCallback:
    callback = RunContractsCallback(tracker=RunTracker(clock), sweep_seconds=1.0)
    callback.tracker.declare("381", EXPENSE_STEPS, within_seconds=120)
    return callback


# ---- Reading the labels -----------------------------------------------------------


def test_labels_are_read_from_session_id_and_step_tag() -> None:
    assert labels_from_call(call_event("381", ["step:check policy"])) == ("381", ["check policy"])


def test_call_without_session_header_has_no_run_id() -> None:
    assert labels_from_call(call_event(None, ["step:check policy"])) == (None, ["check policy"])


def test_tags_without_step_prefix_are_ignored() -> None:
    assert labels_from_call(call_event("381", ["team:finance", "step:"])) == ("381", [])


@pytest.mark.parametrize("kwargs", [{}, {"litellm_params": None}, {"standard_logging_object": "junk"}])
def test_malformed_events_give_no_labels(kwargs: dict) -> None:
    assert labels_from_call(kwargs) == (None, [])


# ---- The listener -----------------------------------------------------------------


def test_successful_call_ticks_its_step(addon: RunContractsCallback) -> None:
    addon.handle_call(call_event("381", ["step:read receipt"]), succeeded=True)

    assert addon.tracker.check("381").done == ("read receipt",)


def test_failed_call_is_noted_but_does_not_tick(addon: RunContractsCallback) -> None:
    addon.handle_call(call_event("381", ["step:check policy"]), succeeded=False)
    report = addon.tracker.check("381")

    assert (report.done, report.failed) == ((), ("check policy",))


def test_call_with_run_id_but_no_step_is_reported_on_the_run(addon: RunContractsCallback, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="run_contracts"):
        addon.handle_call(call_event("381", []), succeeded=True)

    assert addon.tracker.check("381").unexpected == (UNLABELLED_STEP,)
    assert "call for run '381' had no step label" in caplog.text


def test_call_for_undeclared_run_is_logged_not_raised(addon: RunContractsCallback, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="run_contracts"):
        addon.handle_call(call_event("999", ["step:read receipt"]), succeeded=True)

    assert "run '999' was never declared" in caplog.text


def test_step_label_without_run_id_is_logged(addon: RunContractsCallback, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="run_contracts"):
        addon.handle_call(call_event(None, ["step:read receipt"]), succeeded=True)

    assert "labelled with steps ['read receipt'] but no run ID" in caplog.text


def test_unlabelled_traffic_is_ignored_quietly(addon: RunContractsCallback, caplog) -> None:
    with caplog.at_level(logging.DEBUG, logger="run_contracts"):
        addon.handle_call(call_event(None, []), succeeded=True)

    assert caplog.text == ""


def test_a_bug_in_the_listener_never_reaches_the_caller(addon: RunContractsCallback, caplog, monkeypatch) -> None:
    def explode(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(addon.tracker, "record", explode)
    with caplog.at_level(logging.ERROR, logger="run_contracts"):
        addon.handle_call(call_event("381", ["step:read receipt"]), succeeded=True)  # must not raise

    assert "unexpected error while recording a call" in caplog.text


def test_litellm_success_and_failure_hooks_reach_the_listener(addon: RunContractsCallback) -> None:
    async def both() -> None:
        await addon.async_log_success_event(call_event("381", ["step:read receipt"]), None, None, None)
        await addon.async_log_failure_event(call_event("381", ["step:get amount"]), None, None, None)

    asyncio.run(both())
    report = addon.tracker.check("381")

    assert (report.done, report.failed) == (("read receipt",), ("get amount",))


# ---- The sweeper ------------------------------------------------------------------


def test_sweep_once_logs_one_alert_per_incomplete_run(addon: RunContractsCallback, clock: FakeClock, caplog) -> None:
    addon.handle_call(call_event("381", ["step:check policy"]), succeeded=False)
    clock.advance(121)
    with caplog.at_level(logging.WARNING, logger="run_contracts"):
        first = addon.sweep_once()
        second = addon.sweep_once()

    assert ([r.run_id for r in first], second) == (["381"], [])
    assert caplog.text.count("run '381' incomplete") == 1
    assert "missing ['read receipt', 'get amount', 'check policy', 'write summary', 'send to manager']" in caplog.text
    assert "failed attempts ['check policy']" in caplog.text


def test_sweeper_catches_a_silent_run_on_its_own(addon: RunContractsCallback, clock: FakeClock) -> None:
    """The alarm clock, with a fake sleep that moves the fake clock instead of waiting."""
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.advance(seconds)
        if len(sleeps) > 130:
            raise asyncio.CancelledError

    addon._sleep = fake_sleep
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(addon.sweep_forever())

    assert addon.tracker.check("381").status is Status.INCOMPLETE
    assert set(sleeps) == {1.0}


def test_sweeper_survives_a_failed_sweep(addon: RunContractsCallback, caplog, monkeypatch) -> None:
    calls = {"sweeps": 0, "sleeps": 0}

    def flaky_sweep():
        calls["sweeps"] += 1
        if calls["sweeps"] == 1:
            raise RuntimeError("redis down")
        return []

    async def fake_sleep(seconds: float) -> None:
        calls["sleeps"] += 1
        if calls["sleeps"] > 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(addon.tracker, "sweep", flaky_sweep)
    addon._sleep = fake_sleep
    with caplog.at_level(logging.ERROR, logger="run_contracts"), pytest.raises(asyncio.CancelledError):
        asyncio.run(addon.sweep_forever())

    assert calls["sweeps"] == 3
    assert "sweep failed; trying again in 1.0s" in caplog.text


def test_proxy_start_and_stop_run_and_stop_the_sweeper(clock: FakeClock) -> None:
    async def lifecycle() -> tuple[bool, bool]:
        addon = RunContractsCallback(tracker=RunTracker(clock), sweep_seconds=60)
        await addon.async_setup_proxy()
        running = addon._sweeper is not None and not addon._sweeper.done()
        task = addon._sweeper
        await addon.async_close_proxy()
        return running, task.cancelled()

    assert asyncio.run(lifecycle()) == (True, True)


@pytest.mark.parametrize(
    ("environ", "expected"),
    [({}, DEFAULT_SWEEP_SECONDS), ({"RUN_CONTRACTS_SWEEP_SECONDS": ""}, DEFAULT_SWEEP_SECONDS), ({"RUN_CONTRACTS_SWEEP_SECONDS": "0.5"}, 0.5)],
)
def test_sweep_interval_setting(environ: dict, expected: float) -> None:
    assert sweep_seconds_from_env(environ) == expected


@pytest.mark.parametrize("raw", ["fast", "0", "-1", "nan", "inf"])
def test_bad_sweep_interval_setting_is_refused(raw: str) -> None:
    with pytest.raises(ValueError, match="RUN_CONTRACTS_SWEEP_SECONDS must be a"):
        sweep_seconds_from_env({"RUN_CONTRACTS_SWEEP_SECONDS": raw})


# ---- The front desk: /runs ---------------------------------------------------------


@pytest.fixture
def client(clock: FakeClock) -> tuple[TestClient, RunContractsCallback]:
    addon = RunContractsCallback(tracker=RunTracker(clock), sweep_seconds=1.0)
    app = FastAPI()
    app.include_router(addon.build_router())
    return TestClient(app), addon


def test_declare_and_read_back_a_run(client) -> None:
    http, _ = client
    created = http.post("/runs", json={"run_id": "381", "steps": EXPENSE_STEPS, "within_seconds": 120})
    fetched = http.get("/runs/381")

    expected = {
        "run_id": "381",
        "status": "in_progress",
        "expected": EXPENSE_STEPS,
        "done": [],
        "missing": [],
        "late": [],
        "unexpected": [],
        "repeated": [],
        "failed": [],
        "declared_at": 1000.0,
        "deadline": 1120.0,
    }
    assert (created.status_code, created.json()) == (201, expected)
    assert (fetched.status_code, fetched.json()) == (200, expected)


def test_declaring_the_same_run_twice_is_a_409(client) -> None:
    http, _ = client
    body = {"run_id": "381", "steps": ["a"], "within_seconds": 10}
    http.post("/runs", json=body)
    response = http.post("/runs", json=body)

    assert (response.status_code, response.json()) == (409, {"detail": "run '381' was already declared"})


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"steps": ["a"], "within_seconds": 10}, "missing fields: ['run_id']"),
        ({"run_id": "r", "steps": [], "within_seconds": 10}, "run 'r': steps must be a non-empty list of step names, got []"),
        ({"run_id": "r", "steps": ["a"], "within_seconds": 0}, "run 'r': within_seconds must be a positive number, got 0"),
        ({"run_id": "r", "steps": ["a"], "within_seconds": "60"}, "run 'r': within_seconds must be a positive number, got '60'"),
    ],
)
def test_bad_declarations_are_a_400_with_the_reason(client, body: dict, detail: str) -> None:
    http, _ = client
    response = http.post("/runs", json=body)

    assert (response.status_code, response.json()) == (400, {"detail": detail})


def test_unknown_run_is_a_404(client) -> None:
    http, _ = client
    response = http.get("/runs/999")

    assert (response.status_code, response.json()) == (404, {"detail": "run '999' was never declared"})
