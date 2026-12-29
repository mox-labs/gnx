"""A plugin: the components it is projected from, the plugins it requires, and the commands its
text calls.

:class:`Plugin` is the one schema of an entry in ``bundles.yaml``, the manifest gnx projects
plugins from: into this repository (``gnx build``), and into a folder on a person's machine
(``gnx plugin install``).
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Annotated

from pydantic import AfterValidator, Field

from gnx.config import Config
from gnx.problems import Problem, problem

#: A name that is also a directory and an argument of a command, so never a path or an option.
Name = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]


class PackagedSkill(Config):
    """A skill a Python package carries, at ``path`` inside the package."""

    name: Name
    package: Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]*$")]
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
    #: Commands its text calls, which gnx's own distribution has.
    needs: tuple[Name, ...] = ()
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
    """``bundles.yaml``."""

    marketplace: Marketplace
    defaults: Defaults = Defaults()
    # No `min_length`: pydantic would report it too whenever a plugin is refused.
    plugins: Annotated[tuple[Plugin, ...], AfterValidator(_some)]

    @property
    def local(self) -> str:
        """The marketplace's name on a person's machine. A host knows a marketplace by its name
        and lets a second of one name replace the first, so it is not the public one's."""
        return f"{self.marketplace.name}-local"

    def with_required(self, name: str) -> tuple[Plugin, ...]:
        """The plugin ``name``, then every one it requires, those of the required included."""
        named = {plugin.name: plugin for plugin in self.plugins}
        found = [name]
        for each in found:
            found += [other for other in named[each].requires if other not in found]
        return tuple(named[each] for each in found)


def check_bundles(bundles: Bundles, commands: Collection[str]) -> list[Problem]:
    """What no one entry shows: a name used twice, a plugin required that is not here, and a
    need for a command that is not among ``commands``, the workspace's."""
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
        for key, given, allowed, what in (
            ("requires", plugin.requires, others, "other plugin here"),
            ("needs", plugin.needs, tuple(commands), "command a workspace member declares"),
        ):
            found += [
                problem(
                    f"{at}.{key}.{j}",
                    "name_unknown",
                    f"{plugin.name} {key} {name!r}, which is no {what}",
                    allowed=allowed,
                    got=name,
                )
                for j, name in enumerate(given)
                if name not in allowed
            ]
    return found
