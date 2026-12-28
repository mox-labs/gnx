"""gnx: what every component is built on, and the one command line composed from them.

What components share, each module importing pydantic and the standard library alone:

* :mod:`gnx.registry`: extension points, and the implementations registered at each;
* :mod:`gnx.extensions`: the extensions installed distributions declare, and
  :mod:`gnx.installed`, which distribution installs a package;
* :mod:`gnx.type_urls`: the names everything is registered and typed under;
* :mod:`gnx.config`: typed configuration, and :mod:`gnx.files`, which reads it from YAML and
  markdown files (the one that imports a file format);
* :mod:`gnx.problems` and :mod:`gnx.errors`: what is wrong, in a form an agent can act on;
* :mod:`gnx.testing`: what every implementation of a port here must do, as tests.

Importing any of them imports nothing of the ``gnx`` command, which is written over
:mod:`gnx.commandline`.
"""


def __getattr__(name: str) -> str:
    """``__version__``: that of the distribution that installs gnx, read on first use."""
    if name == "__version__":
        from gnx.installed import distribution_of

        return getattr(distribution_of("gnx"), "version", "0+unknown")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
