"""The deliverer contract: what a deliverer implements, and what recon does around it.

**The decision it hides.** How one kind of receiver is reached: a program started, a request
sent. recon knows everything else, once, for every deliverer: which change rows a subscription
keeps, what of a row is given and how its text is cleaned and cut, how long an attempt may
take, how often a failed row is given again and when it is set aside, and the cursor.

A deliverer is an entry at the ``recon.deliverer`` point (``recon._registry``), named by
``type:`` in a subscription's ``deliver:``. Its ``config`` is the schema of the keys it takes
there beyond recon's own; recon validates them and hands the result to both members. It is
built as ``build(**needs)``, with the needs its registration names (:data:`DELIVERER_NEEDS`),
for each delivery of a subscription that names it. Building must be pure: recon also builds
each once a session with stand-in needs that refuse to be used, for the plan to ask ``uses``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

from recon.core.domain.errors import ReconError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pydantic import BaseModel

    from recon.core.domain.documents import Delivery


@dataclass(frozen=True)
class Uses:
    """What delivering under one config uses of this host: ``programs``, the argument list of
    each program it starts, by the key that names it; ``env``, each environment variable it
    reads, with the key that names it. The plan warns of a program a scheduler would fetch
    unpinned and of a variable that is not set; ``credentials`` resolves these variables and
    no other."""

    programs: Mapping[str, Sequence[str]] = field(default_factory=dict)
    env: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Delivered:
    """How one attempt ended. ``error`` says why one that is not ``ok`` failed; it is kept
    with the subscription, marked untrusted, since a receiver may quote what it was given."""

    ok: bool
    error: str = ""


@runtime_checkable
class Deliverer[C: BaseModel](Protocol):
    """Gives a delivery to where a config (``C``, the type it registered) names."""

    def uses(self, settings: C) -> Uses:
        """What delivering under ``settings`` uses of this host. Pure: no I/O."""
        ...

    def deliver(self, delivery: Delivery, settings: C, *, timeout_s: float) -> Delivered:
        """Give ``delivery`` to where ``settings`` names, once, and say how it ended, within
        ``timeout_s`` seconds: past that it has failed, and nothing of the attempt is left
        running. What it raises is a failed attempt too. The same delivery may be given again
        with the same ``id``, so a receiver drops what it has seen by it."""
        ...


#: The needs recon supplies a deliverer's build, each a keyword argument of it.
DELIVERER_NEEDS: Final[dict[str, str]] = {
    "clock": "the Clock port (recon.core.domain.clock)",
    "credentials": "Credentials (recon.core.domain.credentials), of which a deliverer uses "
    "resolve: the value an env:NAME its uses names, or a file:PATH, holds now",
    "post": "Post (recon.core.domain.http): one HTTP POST, sent once, to https or this machine",
    "program_env": "the environment a program is started with: the few variables a desktop "
    "notifier needs, its PATH a scheduled tick's, and nothing else of recon's",
    "project": "the project root, the person's own directory: where a program runs",
}


@dataclass(frozen=True)
class InstalledDeliverer:
    """What recon knows of one registered deliverer: the name a config uses, how to build it
    and with what, its config type, and the one recon built with stand-in needs, which the
    plan asks what a config uses."""

    name: str
    build: Callable[..., Deliverer[Any]]
    needs: frozenset[str]
    declared: Deliverer[Any]
    settings: type[BaseModel]
    summary: str = ""
    package: str = "unknown"

    def uses(self, settings: BaseModel) -> Uses:
        """What it says delivering under ``settings`` uses. Its code is another package's, so
        whatever it raises, or a reply that is no :class:`Uses`, is a ReconError."""
        try:
            said = self.declared.uses(settings)
            return Uses(programs=dict(said.programs), env=dict(said.env))
        except Exception as exc:
            raise ReconError(
                f"deliverer {self.name!r}: its uses() failed: {type(exc).__name__}: {exc}",
                kind="config",
                fix="fix or reinstall the package that registers it",
            ) from exc
