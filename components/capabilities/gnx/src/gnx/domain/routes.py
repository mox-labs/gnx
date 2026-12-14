"""What each command of the gnx family is for, in the words of a person's goal.

``gnx --skill`` is where an agent starts, and it has to get from what a person wants to one
tool before it reads any tool's guide. The entry-point group carries a name and a callable and
nothing about purpose, so the family's five are written here: the one table gnx keeps about
commands it does not own. A command that is not in it is listed by who declares it alone.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    """One command: what to reach for it for, and what it is the wrong tool for."""

    name: str
    purpose: str
    not_for: str


ROUTES: tuple[Route, ...] = (
    Route(
        "ix",
        "decide a question about an agent, a prompt, a skill, a model or a service by "
        "experiment: does the skill fire, is prompt B better than A, may this build ship, "
        "does it hold under load, do the tests catch bugs",
        "checking that code is correct (a test suite), one measurement no decision rests on, "
        "or letting a model's judgement be the verdict",
    ),
    Route(
        "recon",
        "collect records repeatably from HTTP APIs, shell commands, files on disk, web pages, "
        "documents and MCP servers, keep each collection, and answer SQL over them, once or on a "
        "schedule; it calls no model",
        "reading one page or one response once, pages that render with JavaScript, "
        "or writing to a remote system",
    ),
    Route(
        "matrix",
        "run several agent and model steps as one pipeline from a config file, with every row "
        "each step hands on kept in a record you can read and re-run from",
        "scheduling work over time, or two steps that always run in the same order "
        "(call them directly)",
    ),
    Route(
        "hardline",
        "make one call to a model from a script or the shell, by a name you choose, so the "
        "model family behind the name can change without the script changing: a second "
        "model's reading in a script or a CI step, where your script decides what the reply means",
        "a conversation with tools or several turns (that is an agent: matrix or ix)",
    ),
    Route(
        "dao",
        "audit how a project's agent setup is organized (`.claude/` and `CLAUDE.md`) against "
        "a fixed list of parts; it calls no model and writes nothing",
        "checking that Claude Code's own settings, hooks or frontmatter are valid",
    ),
)

PURPOSE: dict[str, str] = {route.name: route.purpose for route in ROUTES}
