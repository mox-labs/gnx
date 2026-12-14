"""ix: Intelligent Experimentation.

One file declares a question about a system and how it will be answered. ix checks it,
plans it and registers it before anything runs; then runs it, one trial at a time, and
reports what the readings say about the decision the file declared.

The names below are the library API: the functions, the documents they return, the three
records an author or an extension writes (``Experiment``, ``Genre``, ``Kind``), and the
errors. The command line calls these and nothing else. Every part of those records
(``SubjectConfig``, ``Margin``, ``Decision``, ``Interval``, ...) and every port an extension
implements (``Subject``, ``Probe``, ``Sensor``, ``Environment``) is exported from
``ix.domain``; the modules inside it are not public. ``ix.mutants`` is mutation testing's
surface (``sample``, ``read``), provisional.
"""

from importlib.metadata import PackageNotFoundError, packages_distributions, version
from typing import TYPE_CHECKING

from ix import mutants
from ix.api import (
    configure_telemetry,
    deviations,
    events,
    genres,
    kinds,
    load,
    plan,
    register,
    report,
    resolve,
    run,
    runs,
    skill,
    start,
    status,
    stop,
    validate,
)
from ix.domain.design import Design
from ix.domain.errors import (
    ERROR_KINDS,
    EXIT_CODES,
    EXIT_MEANINGS,
    EXIT_NEXT,
    ConfigError,
    IxError,
    NotFoundError,
    UnregisteredError,
    UsageError,
)
from ix.domain.experiment import Experiment
from ix.domain.genre import Genre, Genres
from ix.domain.kind import Kind, Kinds
from ix.domain.plan import Plan
from ix.domain.problem import (
    PROBLEM_KINDS,
    InvalidExperimentError,
    Problem,
    Validation,
    error_document,
)
from ix.domain.registration import Deviations, Registered, RegistrationConflictError
from ix.domain.report import Report, Runs, Status


def _version() -> str:
    """The version of the distribution that installs the ``ix`` package when the installed
    metadata names exactly one (``gnx-sdk``'s, from its wheel), else of the one named ``ix`` (an
    editable install, which the metadata names nowhere). Reporting a version is no trust
    decision, so this is not matrix's ownership check."""
    named = set(packages_distributions().get("ix", ()))
    try:
        return version(named.pop() if len(named) == 1 else "ix")
    except PackageNotFoundError:  # running from a source tree that was never installed
        return "0+unknown"


if TYPE_CHECKING:
    #: The version of the distribution that installs ix (``gnx-sdk``'s, from its wheel).
    __version__: str
else:

    def __getattr__(name: str) -> str:
        """``__version__``, read on first use: the metadata takes a tenth of a second or more
        to read, which ``import ix`` does not pay."""
        if name == "__version__":
            return _version()
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "ERROR_KINDS",
    "EXIT_CODES",
    "EXIT_MEANINGS",
    "EXIT_NEXT",
    "PROBLEM_KINDS",
    "ConfigError",
    "Design",
    "Deviations",
    "Experiment",
    "Genre",
    "Genres",
    "InvalidExperimentError",
    "IxError",
    "Kind",
    "Kinds",
    "NotFoundError",
    "Plan",
    "Problem",
    "Registered",
    "RegistrationConflictError",
    "Report",
    "Runs",
    "Status",
    "UnregisteredError",
    "UsageError",
    "Validation",
    "__version__",
    "configure_telemetry",
    "deviations",
    "error_document",
    "events",
    "genres",
    "kinds",
    "load",
    "mutants",
    "plan",
    "register",
    "report",
    "resolve",
    "run",
    "runs",
    "skill",
    "start",
    "status",
    "stop",
    "validate",
]
