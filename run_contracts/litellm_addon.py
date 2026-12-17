"""Run contracts as a LiteLLM proxy add-on.

Load it from the proxy's config.yaml:

    litellm_settings:
      callbacks: run_contracts.litellm_addon.run_contracts

What it adds to the proxy:

    POST /runs              declare a run: {"run_id", "steps", "within_seconds"}
    GET  /runs/{run_id}     the run's report: promised vs happened
    after every AI call     tick off the call's step (or note a failed attempt)
    every few seconds       sweep for overdue runs and log an alert for each

How a call is labelled (both are headers LiteLLM already understands, so the
request body stays plain OpenAI format):

    x-litellm-session-id: 381               which run the call belongs to
    x-litellm-tags: step:check policy       which step of that run it is

The golden rule: this add-on runs inside every AI call, so it must never break
one. Every problem on the call path is logged loudly and the call carries on.
"""

import asyncio
import logging
import math
import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from litellm.integrations.custom_logger import CustomLogger

from run_contracts.clock import Clock, SystemClock
from run_contracts.errors import DuplicateRun, InvalidContract, RunContractError, UnknownRun
from run_contracts.tracker import RunReport, RunTracker

logger = logging.getLogger("run_contracts")

STEP_TAG_PREFIX = "step:"
UNLABELLED_STEP = "(no step label)"
SWEEP_SECONDS_ENV = "RUN_CONTRACTS_SWEEP_SECONDS"
DEFAULT_SWEEP_SECONDS = 5.0


def sweep_seconds_from_env(environ: Mapping[str, str] = os.environ) -> float:
    """How often the sweeper runs. Refuses a bad setting instead of guessing."""
    raw = environ.get(SWEEP_SECONDS_ENV)
    if raw is None or raw.strip() == "":
        return DEFAULT_SWEEP_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        raise ValueError(f"{SWEEP_SECONDS_ENV} must be a number of seconds, got {raw!r}") from None
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"{SWEEP_SECONDS_ENV} must be a positive number of seconds, got {raw!r}")
    return seconds


def report_to_dict(report: RunReport) -> dict[str, Any]:
    data = asdict(report)
    data["status"] = report.status.value
    for key, value in data.items():
        if isinstance(value, tuple):
            data[key] = list(value)
    return data


def describe_incomplete(report: RunReport) -> str:
    """The alert line for a run that missed its deadline."""
    parts = [f"run {report.run_id!r} incomplete: missing {list(report.missing)}"]
    if report.failed:
        parts.append(f"failed attempts {list(report.failed)}")
    if report.unexpected:
        parts.append(f"unexpected steps {list(report.unexpected)}")
    return ", ".join(parts)


def labels_from_call(kwargs: Mapping[str, Any]) -> tuple[str | None, list[str]]:
    """Read the run ID and step labels LiteLLM attached to a finished call.

    The run ID comes from the x-litellm-session-id header, which LiteLLM puts in
    litellm_params.metadata.session_id only when the caller sent it. Step labels
    are the x-litellm-tags entries that start with "step:".
    """
    litellm_params = kwargs.get("litellm_params")
    metadata = litellm_params.get("metadata") if isinstance(litellm_params, Mapping) else None
    run_id = metadata.get("session_id") if isinstance(metadata, Mapping) else None
    if not isinstance(run_id, str) or not run_id.strip():
        run_id = None

    payload = kwargs.get("standard_logging_object")
    tags = payload.get("request_tags") if isinstance(payload, Mapping) else None
    steps: list[str] = []
    for tag in tags if isinstance(tags, (list, tuple)) else ():
        if isinstance(tag, str) and tag.startswith(STEP_TAG_PREFIX):
            step = tag[len(STEP_TAG_PREFIX) :].strip()
            if step and step not in steps:
                steps.append(step)
    return run_id, steps


class RunContractsCallback(CustomLogger):
    def __init__(
        self,
        tracker: RunTracker | None = None,
        clock: Clock | None = None,
        sweep_seconds: float | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        super().__init__()
        self.tracker = tracker if tracker is not None else RunTracker(clock or SystemClock())
        self._sweep_seconds = sweep_seconds
        self._sleep = sleep
        self._sweeper: asyncio.Task | None = None

    # ---- LiteLLM proxy lifecycle -------------------------------------------------

    async def async_setup_proxy(self) -> APIRouter:
        """Runs once when the proxy starts: add the /runs routes and start the sweeper."""
        if self._sweep_seconds is None:
            self._sweep_seconds = sweep_seconds_from_env()
        if self._sweeper is None or self._sweeper.done():
            self._sweeper = asyncio.create_task(self.sweep_forever(), name="run-contracts-sweeper")
        logger.info("run contracts: sweeping for overdue runs every %ss", self._sweep_seconds)
        return self.build_router()

    async def async_close_proxy(self) -> None:
        """Runs when the proxy shuts down: stop the sweeper cleanly."""
        task, self._sweeper = self._sweeper, None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    # ---- The listener: one event per finished AI call ----------------------------

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time) -> None:
        self.handle_call(kwargs, succeeded=True)

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time) -> None:
        self.handle_call(kwargs, succeeded=False)

    def handle_call(self, kwargs: Mapping[str, Any], succeeded: bool) -> None:
        """Tick off (or note the failure of) the step a finished call was labelled with.

        Never raises: a problem here must not break the caller's AI request.
        """
        try:
            run_id, steps = labels_from_call(kwargs)
            if run_id is None:
                if steps:
                    logger.warning("run contracts: a call was labelled with steps %s but no run ID", steps)
                return  # not part of any run: normal traffic, nothing to track
            if not steps:
                logger.warning("run contracts: a call for run %r had no step label", run_id)
                steps = [UNLABELLED_STEP]
            if len(steps) > 1:
                logger.warning("run contracts: a call for run %r had several step labels %s", run_id, steps)
            for step in steps:
                if succeeded:
                    self.tracker.record(run_id, step)
                else:
                    self.tracker.record_failure(run_id, step)
        except UnknownRun as error:
            logger.warning("run contracts: %s; declare it with POST /runs before its calls", error)
        except RunContractError as error:
            logger.warning("run contracts: %s", error)
        except Exception:  # noqa: BLE001 - must never break the caller's AI request
            logger.exception("run contracts: unexpected error while recording a call")

    # ---- The sweeper: the alarm clock --------------------------------------------

    def sweep_once(self) -> list[RunReport]:
        """Judge overdue runs and log one alert per run that just became incomplete."""
        reports = self.tracker.sweep()
        for report in reports:
            logger.warning("run contracts: %s", describe_incomplete(report))
        return reports

    async def sweep_forever(self) -> None:
        """Sweep on a timer until cancelled. One failed sweep never stops the next."""
        interval = self._sweep_seconds or DEFAULT_SWEEP_SECONDS
        while True:
            await self._sleep(interval)
            try:
                self.sweep_once()
            except Exception:  # noqa: BLE001 - the alarm clock must keep running
                logger.exception("run contracts: sweep failed; trying again in %ss", interval)

    # ---- The front desk: /runs ---------------------------------------------------

    def build_router(self) -> APIRouter:
        router = APIRouter(tags=["run contracts"])

        @router.post("/runs", status_code=201)
        async def declare_run(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
            missing = [key for key in ("run_id", "steps", "within_seconds") if key not in body]
            if missing:
                raise HTTPException(status_code=400, detail=f"missing fields: {missing}")
            try:
                report = self.tracker.declare(body["run_id"], body["steps"], body["within_seconds"])
            except DuplicateRun as error:
                raise HTTPException(status_code=409, detail=str(error)) from None
            except InvalidContract as error:
                raise HTTPException(status_code=400, detail=str(error)) from None
            return report_to_dict(report)

        @router.get("/runs/{run_id}")
        async def get_run(run_id: str) -> dict[str, Any]:
            try:
                return report_to_dict(self.tracker.check(run_id))
            except UnknownRun as error:
                raise HTTPException(status_code=404, detail=str(error)) from None

        return router


# The instance the proxy's config.yaml points at.
run_contracts = RunContractsCallback()
