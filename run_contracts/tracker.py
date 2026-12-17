"""The run tracker: declare a run, record its steps, check it against its deadline.

How a run moves:

    declare ──► IN_PROGRESS ──► COMPLETE     every step arrived by the deadline
                     │
                     └────────► INCOMPLETE   the deadline passed with steps still open

Once a run is COMPLETE or INCOMPLETE, its verdict is locked. A step that turns
up after an INCOMPLETE verdict is recorded as late; it never undoes the verdict.

Only a successful call ticks a step off. A failed call is noted as a failed
attempt: the step was tried, but it didn't happen.

The tracker only acts when it's called. A run whose agent went silent makes no
calls, so something has to call sweep() regularly: the deadline sweeper.
"""

import math
from dataclasses import dataclass, field
from enum import Enum

from run_contracts.clock import Clock
from run_contracts.errors import DuplicateRun, InvalidContract, InvalidStep, UnknownRun


class Status(str, Enum):
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


@dataclass(frozen=True)
class RunReport:
    """Everything known about one run at one moment. Promised vs happened."""

    run_id: str
    status: Status
    expected: tuple[str, ...]  # the steps promised, in the declared order
    done: tuple[str, ...]  # promised steps that arrived by the deadline, in arrival order
    missing: tuple[str, ...]  # promised steps not done by the deadline (empty until judged)
    late: tuple[str, ...]  # promised steps that arrived after an INCOMPLETE verdict
    unexpected: tuple[str, ...]  # steps that aren't in the contract at all
    repeated: tuple[str, ...]  # steps seen more than once (retries), counted once
    failed: tuple[str, ...]  # one entry per failed attempt, in the order they failed
    declared_at: float
    deadline: float


@dataclass
class _Run:
    run_id: str
    expected: tuple[str, ...]
    declared_at: float
    deadline: float
    status: Status = Status.IN_PROGRESS
    done: list[str] = field(default_factory=list)
    late: list[str] = field(default_factory=list)
    unexpected: list[str] = field(default_factory=list)
    repeated: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    alerted: bool = False  # True once sweep() has reported this run as INCOMPLETE

    def is_open(self) -> bool:
        return self.status is Status.IN_PROGRESS

    def open_steps(self) -> tuple[str, ...]:
        return tuple(step for step in self.expected if step not in self.done)


class RunTracker:
    """Holds every declared run in memory.

    Not thread-safe: it's built for one async event loop, which is how LiteLLM
    runs callbacks. Sharing runs across several servers is a later step.
    """

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._runs: dict[str, _Run] = {}

    def declare(self, run_id: str, steps: list[str] | tuple[str, ...], within_seconds: float) -> RunReport:
        """Promise a list of steps, to be done within `within_seconds` from now."""
        if not isinstance(run_id, str) or not run_id.strip():
            raise InvalidContract(f"run ID must be a non-empty string, got {run_id!r}")
        if run_id in self._runs:
            raise DuplicateRun(f"run {run_id!r} was already declared")
        if isinstance(steps, str) or not isinstance(steps, (list, tuple)) or not steps:
            raise InvalidContract(f"run {run_id!r}: steps must be a non-empty list of step names, got {steps!r}")
        for step in steps:
            if not isinstance(step, str) or not step.strip():
                raise InvalidContract(f"run {run_id!r}: every step must be a non-empty string, got {step!r}")
        repeated = sorted({step for step in steps if steps.count(step) > 1})
        if repeated:
            raise InvalidContract(f"run {run_id!r}: each step can be listed once, repeated: {repeated}")
        if (
            isinstance(within_seconds, bool)
            or not isinstance(within_seconds, (int, float))
            or not math.isfinite(within_seconds)
            or within_seconds <= 0
        ):
            raise InvalidContract(
                f"run {run_id!r}: within_seconds must be a positive number, got {within_seconds!r}"
            )

        declared_at = self._clock.now()
        # The only maths in step 1: deadline = declared_at + within_seconds
        deadline = declared_at + within_seconds
        run = _Run(run_id=run_id, expected=tuple(steps), declared_at=declared_at, deadline=deadline)
        self._runs[run_id] = run
        return self._report(run)

    def record(self, run_id: str, step: str) -> RunReport:
        """Tick off one step. Called once per AI call the agent makes."""
        if not isinstance(step, str) or not step.strip():
            raise InvalidStep(f"run {run_id!r}: step must be a non-empty string, got {step!r}")
        run = self._get(run_id)
        # Judge first: a step that arrives after the deadline must not sneak in on time.
        self._judge_if_due(run)

        if step not in run.expected:
            run.unexpected.append(step)
        elif step in run.done or step in run.late:
            if step not in run.repeated:
                run.repeated.append(step)
        elif run.status is Status.INCOMPLETE:
            run.late.append(step)
        else:
            run.done.append(step)
            if not run.open_steps():
                run.status = Status.COMPLETE
        return self._report(run)

    def record_failure(self, run_id: str, step: str) -> RunReport:
        """Note a step whose call failed. It does not tick the step off."""
        if not isinstance(step, str) or not step.strip():
            raise InvalidStep(f"run {run_id!r}: step must be a non-empty string, got {step!r}")
        run = self._get(run_id)
        self._judge_if_due(run)
        run.failed.append(step)
        return self._report(run)

    def check(self, run_id: str) -> RunReport:
        """The state of one run right now."""
        run = self._get(run_id)
        self._judge_if_due(run)
        return self._report(run)

    def sweep(self) -> list[RunReport]:
        """Judge every open run whose deadline has passed, and report each INCOMPLETE run once.

        A run can also become INCOMPLETE earlier, when record() or check() happens
        to look at it after its deadline. Those runs haven't been alerted on yet,
        so they're reported here too. Every INCOMPLETE run is returned by exactly
        one sweep, oldest deadline first.
        """
        to_alert: list[RunReport] = []
        for run in sorted(self._runs.values(), key=lambda r: (r.deadline, r.run_id)):
            self._judge_if_due(run)
            if run.status is Status.INCOMPLETE and not run.alerted:
                run.alerted = True
                to_alert.append(self._report(run))
        return to_alert

    def _get(self, run_id: str) -> _Run:
        try:
            return self._runs[run_id]
        except KeyError:
            raise UnknownRun(f"run {run_id!r} was never declared") from None

    def _judge_if_due(self, run: _Run) -> bool:
        """Lock an open run as INCOMPLETE once its deadline has passed.

        A step at exactly the deadline still counts: only a time strictly
        after the deadline is late. Returns True if this call made the verdict.
        """
        if run.is_open() and self._clock.now() > run.deadline:
            run.status = Status.INCOMPLETE
            return True
        return False

    @staticmethod
    def _report(run: _Run) -> RunReport:
        return RunReport(
            run_id=run.run_id,
            status=run.status,
            expected=run.expected,
            done=tuple(run.done),
            missing=run.open_steps() if run.status is Status.INCOMPLETE else (),
            late=tuple(run.late),
            unexpected=tuple(run.unexpected),
            repeated=tuple(run.repeated),
            failed=tuple(run.failed),
            declared_at=run.declared_at,
            deadline=run.deadline,
        )
