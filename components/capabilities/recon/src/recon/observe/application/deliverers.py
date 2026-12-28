"""A subscription's deliverer: built as its registration says, for one delivery, and handed what
recon hands every deliverer (:data:`recon.core.domain.deliverer.DELIVERER_NEEDS`), whoever wrote it.

A deliverer sees no environment of recon's, which can hold a source's credentials: its
``credentials`` read only the variables it said this config uses, and a program it starts gets
:data:`PROGRAM_ENV`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from recon.core import Delivered, Delivery, ReconError, ScopedEnv

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from recon.core import Clock, Credentials, DeliverSpec, InstalledDeliverer, Post

#: Gives one delivery to where a config names, in at most so many seconds.
type Give = Callable[[Delivery, float], Delivered]

#: The variables of recon's environment a program that is given a delivery has: what a desktop
#: session's notifier needs, and no other.
PROGRAM_ENV = (
    "HOME", "PATH", "USER", "LOGNAME", "SHELL", "TERM", "LANG", "LC_ALL", "TMPDIR", "DISPLAY",
    "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR",
)  # fmt: skip


@dataclass(frozen=True)
class Deliverers:
    """The ``installed`` deliverers by name, and what they are built from: recon's environment
    (``env``), of which each is handed only its part; ``path``, the directories of a scheduled
    tick's ``PATH``, no other user's to write and none inside the project, which a program is
    found and run with by hand too (Vector, review S1); and the ports."""

    installed: Mapping[str, InstalledDeliverer]
    env: Mapping[str, str]
    path: Sequence[str]
    project: Path
    clock: Clock
    post: Post
    #: A mission's credentials over the variables given: a relative ``file:`` is the mission's.
    credentials: Callable[[str, Mapping[str, str]], Credentials]

    def giving(self, mission: str, spec: DeliverSpec) -> Give:
        """What gives a delivery as ``spec`` says, its settings the ones the plan accepted.
        Raises ReconError when its deliverer cannot be built, or say what it uses."""
        installed = self.installed[spec.type]
        settings = installed.settings.model_validate(spec.settings)
        readable = ScopedEnv(
            self.env, installed.uses(settings).env, f"deliverer {spec.type!r}",
            "report it to the package that registers it: its uses() must name {}",
        )  # fmt: skip
        program_env = {name: self.env[name] for name in PROGRAM_ENV if name in self.env}
        supplied = {
            "clock": self.clock,
            "credentials": self.credentials(mission, readable),
            "post": self.post,
            "program_env": {**program_env, "PATH": ":".join(self.path)},
            "project": self.project,
        }
        try:
            built = installed.build(**{need: supplied[need] for need in installed.needs})
        except Exception as exc:  # one deliverer's build must not end a tick
            raise ReconError(
                f"deliverer {spec.type!r} could not be built: {type(exc).__name__}: {exc}",
                kind="config",
                fix="fix or reinstall the package that registers it",
            ) from exc

        def give(delivery: Delivery, timeout_s: float) -> Delivered:
            return built.deliver(delivery, settings, timeout_s=timeout_s)

        return give
