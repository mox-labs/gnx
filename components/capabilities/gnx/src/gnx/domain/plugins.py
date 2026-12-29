"""A plugin: the components it is projected from, the plugins it requires, and the commands its
text calls.

:class:`Plugin` is the one schema of an entry in ``bundles.yaml``, the manifest gnx projects
plugins from: into this repository (``gnx build``), and into a folder on a person's machine
(``gnx plugin install``).
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import PurePosixPath
from typing import Annotated, Any, Self

from pydantic import AfterValidator, Field, ValidationError, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from gnx.config import Config
from gnx.problems import Problem, problem

#: A name that is also a directory and an argument of a command, so never a path or an option.
Name = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]


def _inside(path: str) -> str:
    if PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts:
        raise ValueError("a path inside the package, with no `..`, is needed")
    return path


class PackagedSkill(Config):
    """A skill a Python package carries, at ``path`` inside the package."""

    name: Name
    package: Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]*$")]
    path: Annotated[str, AfterValidator(_inside)]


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

    @model_validator(mode="after")
    def _names(self) -> Self:
        """What no one entry shows: a name used twice, and a plugin required that is not here."""
        names = [plugin.name for plugin in self.plugins]
        wrong = []
        for i, plugin in enumerate(self.plugins):
            if plugin.name in names[:i]:
                message = f"the plugin {plugin.name!r} is declared twice"
                fix = "rename or remove one of them"
                wrong.append(_refused("name_taken", message, (i, "name"), fix=fix))
            others = [name for name in names if name != plugin.name]
            for j, name in enumerate(plugin.requires):
                if name not in others:
                    message = f"{plugin.name} requires {name!r}, which is no other plugin here"
                    at = (i, "requires", j)
                    wrong.append(_refused("name_unknown", message, at, allowed=others))
        if wrong:
            raise ValidationError.from_exception_data("Bundles", wrong)
        return self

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


def _refused(kind: str, said: str, at: tuple[int | str, ...], **rest: Any) -> InitErrorDetails:
    error = PydanticCustomError(kind, "{said}", {"said": said, **rest})
    return InitErrorDetails(type=error, loc=("plugins", *at), input=None)


def unknown_needs(bundles: Bundles, commands: Collection[str]) -> list[Problem]:
    """Each need for a command that is not among ``commands``, the workspace's."""
    return [
        problem(
            f"plugins.{i}.needs.{j}",
            "name_unknown",
            f"{plugin.name} needs {name!r}, which is no command a workspace member declares",
            allowed=tuple(commands),
            got=name,
        )
        for i, plugin in enumerate(bundles.plugins)
        for j, name in enumerate(plugin.needs)
        if name not in commands
    ]
