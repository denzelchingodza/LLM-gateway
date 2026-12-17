"""Step 1 pass marks, written before the code:

1. All steps before the deadline: COMPLETE
2. A step missing when the deadline passes: INCOMPLETE, naming exactly that step
3. A step missing but the deadline not passed yet: still IN_PROGRESS (no false alarm)
4. A step at exactly the deadline counts; one second later doesn't
5. The same step twice (a retry) is counted once
6. A step that isn't in the contract is reported, not dropped
7. Each bad request raises its own clear error
8. No test uses real time (every test uses FakeClock)
9. Every test can fail: break the code, see red, put it back, see green

Plus: a silent run is caught by sweep(), each overdue run is reported once,
and a step after an INCOMPLETE verdict is recorded as late without undoing it.
"""

import pytest

from run_contracts import (
    DuplicateRun,
    FakeClock,
    InvalidContract,
    InvalidStep,
    RunReport,
    RunTracker,
    Status,
    UnknownRun,
)

EXPENSE_STEPS = ("read receipt", "get amount", "check policy", "write summary", "send to manager")
DECLARED_AT = 1_000.0
WITHIN = 120.0
DEADLINE = DECLARED_AT + WITHIN  # 1120.0, worked out by hand


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(start=DECLARED_AT)


@pytest.fixture
def tracker(clock: FakeClock) -> RunTracker:
    t = RunTracker(clock)
    t.declare("381", list(EXPENSE_STEPS), within_seconds=WITHIN)
    return t


def _report(status: Status, **changes) -> RunReport:
    """The full report for run 381, with only the fields a test expects to differ."""
    fields = dict(
        run_id="381",
        status=status,
        expected=EXPENSE_STEPS,
        done=(),
        missing=(),
        late=(),
        unexpected=(),
        repeated=(),
        failed=(),
        declared_at=DECLARED_AT,
        deadline=DEADLINE,
    )
    fields.update(changes)
    return RunReport(**fields)


# Pass mark 1
def test_all_steps_before_deadline_is_complete(tracker: RunTracker, clock: FakeClock) -> None:
    for step in EXPENSE_STEPS:
        clock.advance(10)
        tracker.record("381", step)

    assert tracker.check("381") == _report(Status.COMPLETE, done=EXPENSE_STEPS)


# Pass mark 2: the expense agent from the README
def test_skipped_policy_check_is_incomplete_and_named(tracker: RunTracker, clock: FakeClock) -> None:
    for step in ("read receipt", "get amount", "write summary", "send to manager"):
        tracker.record("381", step)
    clock.advance(WITHIN + 1)

    assert tracker.check("381") == _report(
        Status.INCOMPLETE,
        done=("read receipt", "get amount", "write summary", "send to manager"),
        missing=("check policy",),
    )


# Pass mark 3
def test_missing_step_before_deadline_is_still_in_progress(tracker: RunTracker, clock: FakeClock) -> None:
    for step in ("read receipt", "get amount"):
        tracker.record("381", step)
    clock.advance(WITHIN - 1)

    assert tracker.check("381") == _report(Status.IN_PROGRESS, done=("read receipt", "get amount"))


# Pass mark 4
def test_step_at_exactly_the_deadline_counts(tracker: RunTracker, clock: FakeClock) -> None:
    for step in EXPENSE_STEPS[:-1]:
        tracker.record("381", step)
    clock.advance(WITHIN)  # now == deadline

    assert tracker.record("381", "send to manager") == _report(Status.COMPLETE, done=EXPENSE_STEPS)


def test_step_one_second_after_the_deadline_is_late(tracker: RunTracker, clock: FakeClock) -> None:
    for step in EXPENSE_STEPS[:-1]:
        tracker.record("381", step)
    clock.advance(WITHIN + 1)

    assert tracker.record("381", "send to manager") == _report(
        Status.INCOMPLETE,
        done=EXPENSE_STEPS[:-1],
        missing=("send to manager",),
        late=("send to manager",),
    )


# Pass mark 5
def test_retried_step_is_counted_once(tracker: RunTracker) -> None:
    tracker.record("381", "read receipt")
    tracker.record("381", "read receipt")
    tracker.record("381", "read receipt")

    assert tracker.check("381") == _report(
        Status.IN_PROGRESS, done=("read receipt",), repeated=("read receipt",)
    )


# Pass mark 6
def test_step_not_in_contract_is_reported(tracker: RunTracker) -> None:
    tracker.record("381", "email the CEO")

    assert tracker.check("381") == _report(Status.IN_PROGRESS, unexpected=("email the CEO",))


def test_unexpected_step_does_not_complete_a_run(tracker: RunTracker, clock: FakeClock) -> None:
    for step in EXPENSE_STEPS[:-1]:
        tracker.record("381", step)
    tracker.record("381", "email the CEO")
    clock.advance(WITHIN + 1)

    assert tracker.check("381") == _report(
        Status.INCOMPLETE,
        done=EXPENSE_STEPS[:-1],
        missing=("send to manager",),
        unexpected=("email the CEO",),
    )


# The deadline sweeper: catching a run that went completely silent
def test_silent_run_is_caught_by_sweep(tracker: RunTracker, clock: FakeClock) -> None:
    clock.advance(WITHIN + 1)  # nothing was ever recorded, nobody called check()

    assert tracker.sweep() == [_report(Status.INCOMPLETE, missing=EXPENSE_STEPS)]


def test_sweep_before_the_deadline_reports_nothing(tracker: RunTracker, clock: FakeClock) -> None:
    clock.advance(WITHIN)

    assert tracker.sweep() == []


def test_sweep_reports_each_overdue_run_once(tracker: RunTracker, clock: FakeClock) -> None:
    clock.advance(WITHIN + 1)
    first = tracker.sweep()
    second = tracker.sweep()

    assert (len(first), second) == (1, [])


def test_sweep_reports_overdue_runs_oldest_deadline_first(clock: FakeClock) -> None:
    tracker = RunTracker(clock)
    tracker.declare("slow", ["a"], within_seconds=60)  # deadline 1060
    tracker.declare("fast", ["a"], within_seconds=30)  # deadline 1030
    tracker.declare("done", ["a"], within_seconds=30)
    tracker.record("done", "a")
    clock.advance(61)

    assert [r.run_id for r in tracker.sweep()] == ["fast", "slow"]


def test_run_judged_by_check_is_still_reported_by_the_next_sweep(tracker: RunTracker, clock: FakeClock) -> None:
    """Found by the step 2 integration test: looking a run up must not swallow its alert."""
    clock.advance(WITHIN + 1)
    tracker.check("381")  # judges the run INCOMPLETE before the sweeper gets to it

    assert (tracker.sweep(), tracker.sweep()) == ([_report(Status.INCOMPLETE, missing=EXPENSE_STEPS)], [])


def test_run_judged_by_a_late_step_is_still_reported_by_the_next_sweep(tracker: RunTracker, clock: FakeClock) -> None:
    clock.advance(WITHIN + 1)
    tracker.record("381", "read receipt")

    assert [r.run_id for r in tracker.sweep()] == ["381"]


# Locked verdicts ("lock the door")
def test_late_step_does_not_undo_incomplete(tracker: RunTracker, clock: FakeClock) -> None:
    clock.advance(WITHIN + 1)
    tracker.sweep()
    for step in EXPENSE_STEPS:
        tracker.record("381", step)

    assert tracker.check("381") == _report(
        Status.INCOMPLETE, missing=EXPENSE_STEPS, late=EXPENSE_STEPS
    )


def test_late_step_sent_twice_is_counted_once(tracker: RunTracker, clock: FakeClock) -> None:
    clock.advance(WITHIN + 1)
    tracker.record("381", "read receipt")
    tracker.record("381", "read receipt")

    assert tracker.check("381") == _report(
        Status.INCOMPLETE,
        missing=EXPENSE_STEPS,
        late=("read receipt",),
        repeated=("read receipt",),
    )


def test_complete_run_stays_complete_after_its_deadline(tracker: RunTracker, clock: FakeClock) -> None:
    for step in EXPENSE_STEPS:
        tracker.record("381", step)
    clock.advance(WITHIN * 10)

    assert (tracker.sweep(), tracker.check("381")) == ([], _report(Status.COMPLETE, done=EXPENSE_STEPS))


def test_declare_returns_the_new_run(clock: FakeClock) -> None:
    assert RunTracker(clock).declare("381", list(EXPENSE_STEPS), WITHIN) == _report(Status.IN_PROGRESS)


# Pass mark 7: every bad request gets its own clear error
def test_step_for_undeclared_run_raises_unknown_run(tracker: RunTracker) -> None:
    with pytest.raises(UnknownRun, match="'999' was never declared"):
        tracker.record("999", "read receipt")


def test_check_for_undeclared_run_raises_unknown_run(tracker: RunTracker) -> None:
    with pytest.raises(UnknownRun, match="'999' was never declared"):
        tracker.check("999")


def test_declaring_a_run_twice_raises_duplicate_run(tracker: RunTracker) -> None:
    with pytest.raises(DuplicateRun, match="'381' was already declared"):
        tracker.declare("381", ["a"], within_seconds=10)


@pytest.mark.parametrize(
    ("run_id", "steps", "within_seconds", "message"),
    [
        ("", ["a"], 10, "run ID must be a non-empty string"),
        ("   ", ["a"], 10, "run ID must be a non-empty string"),
        (None, ["a"], 10, "run ID must be a non-empty string"),
        ("r", [], 10, "steps must be a non-empty list"),
        ("r", "abc", 10, "steps must be a non-empty list"),
        ("r", None, 10, "steps must be a non-empty list"),
        ("r", ["a", ""], 10, "every step must be a non-empty string"),
        ("r", ["a", 3], 10, "every step must be a non-empty string"),
        ("r", ["a", "b", "a"], 10, r"each step can be listed once, repeated: \['a'\]"),
        ("r", ["a"], 0, "within_seconds must be a positive number"),
        ("r", ["a"], -5, "within_seconds must be a positive number"),
        ("r", ["a"], float("inf"), "within_seconds must be a positive number"),
        ("r", ["a"], float("nan"), "within_seconds must be a positive number"),
        ("r", ["a"], True, "within_seconds must be a positive number"),
        ("r", ["a"], "60", "within_seconds must be a positive number"),
    ],
)
def test_bad_contract_raises_invalid_contract(clock, run_id, steps, within_seconds, message) -> None:
    tracker = RunTracker(clock)
    with pytest.raises(InvalidContract, match=message):
        tracker.declare(run_id, steps, within_seconds)
    assert tracker.sweep() == []  # a refused contract leaves nothing behind


@pytest.mark.parametrize("step", ["", "   ", None, 7])
def test_bad_step_name_raises_invalid_step(tracker: RunTracker, step) -> None:
    with pytest.raises(InvalidStep, match="step must be a non-empty string"):
        tracker.record("381", step)


# The fake clock itself
@pytest.mark.parametrize("seconds", [-1, float("nan"), float("inf")])
def test_fake_clock_refuses_to_go_backwards_or_jump_forever(seconds) -> None:
    with pytest.raises(ValueError, match="only move forward by a finite amount"):
        FakeClock().advance(seconds)


# Step 2 decision: only a successful call ticks a step off
def test_failed_call_does_not_tick_the_step(tracker: RunTracker) -> None:
    tracker.record_failure("381", "check policy")

    assert tracker.check("381") == _report(Status.IN_PROGRESS, failed=("check policy",))


def test_failed_then_successful_retry_ticks_the_step(tracker: RunTracker) -> None:
    tracker.record_failure("381", "check policy")
    tracker.record("381", "check policy")

    assert tracker.check("381") == _report(
        Status.IN_PROGRESS, done=("check policy",), failed=("check policy",)
    )


def test_only_failed_policy_check_leaves_run_incomplete(tracker: RunTracker, clock: FakeClock) -> None:
    for step in ("read receipt", "get amount", "write summary", "send to manager"):
        tracker.record("381", step)
    tracker.record_failure("381", "check policy")
    tracker.record_failure("381", "check policy")
    clock.advance(WITHIN + 1)

    assert tracker.check("381") == _report(
        Status.INCOMPLETE,
        done=("read receipt", "get amount", "write summary", "send to manager"),
        missing=("check policy",),
        failed=("check policy", "check policy"),
    )


def test_failure_for_undeclared_run_raises_unknown_run(tracker: RunTracker) -> None:
    with pytest.raises(UnknownRun, match="'999' was never declared"):
        tracker.record_failure("999", "check policy")


@pytest.mark.parametrize("step", ["", None])
def test_failure_with_bad_step_name_raises_invalid_step(tracker: RunTracker, step) -> None:
    with pytest.raises(InvalidStep, match="step must be a non-empty string"):
        tracker.record_failure("381", step)
