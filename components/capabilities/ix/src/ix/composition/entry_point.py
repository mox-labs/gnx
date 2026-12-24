"""ix's ``gnx.extensions`` entry point: everything ix plugs into the registry.

ix declares one extension point for each of its ports (:data:`ix.extension.POINTS`), one for a
genre and one for a mutant source. It registers its run path's components and row schemas, its
genres (each a file under ``ix/genres``) and its adapters (:mod:`ix.composition.adapters`).
"""

from __future__ import annotations

from importlib.resources import files
from typing import TYPE_CHECKING

from ix.adapters._in.matrix_components import COMPONENTS, NEED, PAYLOADS
from ix.composition.adapters import register_adapters
from ix.domain import schema
from ix.domain.types import SPECS
from ix.extension import GENRE, MUTANT_SOURCE, POINTS, PORTS, MutantSource

if TYPE_CHECKING:
    from gnx.registry import Registry


def register_run_path(registry: Registry) -> None:
    """Declare ix's points and register all of ix but its adapters: its components and row
    schemas, and the genres it ships. It ships no mutant source."""
    for port, point in POINTS.items():
        registry.add_point(point, port=PORTS[port], declares=SPECS[port], must_declare=True)
    registry.add_point(GENRE)
    registry.add_point(MUTANT_SOURCE, port=MutantSource)
    for type_url, (build, summary) in COMPONENTS.items():
        registry.register("component", type_url, build, needs={NEED}, summary=summary)
    for kind, model in PAYLOADS.items():
        registry.register("payload-type", kind, model)
    for file in (files("ix") / "genres").iterdir():
        name = schema.url("genre", file.name.removesuffix(".yaml"))
        registry.register(GENRE, name, lambda file=file: file)


def register(registry: Registry) -> None:
    """Register the run path and the adapters ix ships."""
    register_run_path(registry)
    register_adapters(registry)
