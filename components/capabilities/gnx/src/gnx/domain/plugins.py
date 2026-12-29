"""A plugin: the components it is projected from, the plugins it requires, and the programs its
text calls.

:class:`Plugin` is the one schema of an entry in ``components/bundles.yaml``. ``gnx build``
projects each into a Claude Code plugin and carries them all in the :class:`Index`, which is how
an installed gnx knows the catalog with no clone beside it.

A **need** is a command, and the versions of the distribution every component is released in
that have it as the plugin's text describes it. The range is over that distribution, because it
is what a person installs and what each of its commands reports as its version.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal

from packaging.specifiers import SpecifierSet
from pydantic import AfterValidator, Field

from gnx.config import Config
from gnx.problems import Problem, problem


def _range(text: str) -> str:
    if not text.strip():
        raise ValueError("a version range is needed, such as '>=0.1'")
    SpecifierSet(text)  # its error is a ValueError that quotes the text
    return text


#: A name that is also a directory and an argument of a command, so never a path or an option.
Name = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
VersionRange = Annotated[str, AfterValidator(_range)]


class Need(Config):
    """A command the plugin's text calls, and the releases it calls it in."""

    command: Name
    version: VersionRange
    extra: Name | None = None


class PackagedSkill(Config):
    """A skill a capability's package carries, at ``path`` from the repository's root."""

    name: Name
    path: str


class Author(Config):
    name: str
    email: str | None = None


class Plugin(Config):
    name: Name
    version: Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
    description: str
    category: str | None = None
    keywords: tuple[str, ...] = ()
    agents: tuple[Name, ...] = ()
    skills: tuple[Name, ...] = ()
    external_skills: tuple[PackagedSkill, ...] = ()
    #: Other plugins of this catalog, which the host installs with this one.
    requires: tuple[Name, ...] = ()
    needs: tuple[Need, ...] = ()
    author: Author | None = None
    license: str | None = None
    homepage: str | None = None
    repository: str | None = None

    @property
    def skill_names(self) -> tuple[str, ...]:
        return (*self.skills, *(skill.name for skill in self.external_skills))


class About(Config):
    description: str


class Marketplace(Config):
    name: Name
    #: Where a host installs from: a GitHub ``owner/repo``.
    source: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")]
    owner: Author | None = None
    metadata: About | None = None


class Defaults(Config):
    """What a plugin that does not say its own takes."""

    author: Author | None = None
    license: str | None = None


def _some(plugins: tuple[Plugin, ...]) -> tuple[Plugin, ...]:
    if not plugins:
        raise ValueError("at least one plugin is needed")
    return plugins


class Bundles(Config):
    """``components/bundles.yaml``."""

    marketplace: Marketplace
    defaults: Defaults = Defaults()
    # No `min_length`: pydantic would report it too whenever a plugin is refused.
    plugins: Annotated[tuple[Plugin, ...], AfterValidator(_some)]


class Index(Config):
    """The catalog's plugins, as the package carries them."""

    schema_: Annotated[Literal["gnx.v1.plugins"], Field(alias="schema")] = "gnx.v1.plugins"
    marketplace: Name
    source: str
    #: What the needs' version ranges are over, and what is installed to meet them.
    distribution: str
    plugins: tuple[Plugin, ...]


@dataclass(frozen=True)
class Release:
    """The one distribution the workspace's members are released in."""

    name: str
    version: str
    commands: tuple[str, ...]
    extras: tuple[str, ...]


def check_bundles(bundles: Bundles, release: Release) -> list[Problem]:
    """What no one entry shows: a name used twice, a plugin required that is not here, and a
    need the release does not meet."""
    found: list[Problem] = []
    names = tuple(plugin.name for plugin in bundles.plugins)
    for i, plugin in enumerate(bundles.plugins):
        at = f"plugins.{i}"
        if plugin.name in names[:i]:
            message = f"the plugin {plugin.name!r} is declared twice"
            found.append(
                problem(f"{at}.name", "name_taken", message, fix="rename or remove one of them")
            )
        others = tuple(name for name in names if name != plugin.name)
        for j, other in enumerate(plugin.requires):
            if other not in others:
                message = f"{plugin.name} requires {other!r}, which is no other plugin here"
                found.append(
                    problem(
                        f"{at}.requires.{j}", "name_unknown", message, allowed=others, got=other
                    )
                )
        for j, need in enumerate(plugin.needs):
            where = f"{at}.needs.{j}"
            if need.command not in release.commands:
                message = f"no workspace member declares the command {need.command!r}"
                found.append(
                    problem(
                        f"{where}.command",
                        "name_unknown",
                        message,
                        allowed=release.commands,
                        got=need.command,
                    )
                )
            if need.extra is not None and need.extra not in release.extras:
                message = f"no workspace member declares the extra {need.extra!r}"
                found.append(
                    problem(
                        f"{where}.extra",
                        "name_unknown",
                        message,
                        allowed=release.extras,
                        got=need.extra,
                    )
                )
            if not _holds(need.version, release.version):
                found.append(
                    problem(
                        f"{where}.version",
                        "invalid_value",
                        f"{release.name} here is {release.version}, outside {need.version}",
                        fix=f"give a range of {release.name} versions that has {release.version}",
                        got=need.version,
                    )
                )
    return found


def _holds(version_range: str, version: str) -> bool:
    return SpecifierSet(version_range).contains(version, prereleases=True)
