"""Every way the tracker can refuse a request, each with its own name.

Nothing fails silently: a bad request raises one of these with a message
that says what was wrong and with which run.
"""


class RunContractError(Exception):
    """Base class, so callers can catch every tracker error in one place."""


class InvalidContract(RunContractError):
    """A run was declared with something that can't be checked, such as no steps."""


class DuplicateRun(RunContractError):
    """A run ID was declared twice."""


class UnknownRun(RunContractError):
    """A step or check named a run that was never declared."""


class InvalidStep(RunContractError):
    """A step name that isn't a non-empty string."""
