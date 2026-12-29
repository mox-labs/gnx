# gnx as a library: what components share

What every gnx component is built on: the registry its extensions come through, the type URLs
they are named under, configuration read as types, and the form a problem and an error take. A
component that needs one imports its module; importing any loads nothing of the `gnx` command.

| Module | What |
|---|---|
| [`gnx.registry`](#the-registry) | extension points, and the implementations registered at each |
| [`gnx.extensions`](#discovery) | the extensions installed distributions declare |
| [`gnx.installed`](#discovery) | which distribution installs a package |
| [`gnx.type_urls`](#type-urls) | the names everything is registered and typed under |
| [`gnx.config`, `gnx.files`](#typed-configuration) | documents read as typed config |
| [`gnx.problems`, `gnx.errors`](#problems-and-errors) | what is wrong, in a form an agent can act on |
| [`gnx.testing`](#conformance) | what every implementation of a port here must do, as tests |

[CONTRACT.md](../../CONTRACT.md) says how far each is promised.

## The registry

```python
from gnx.config import Config
from gnx.registry import Registry


class ProbeSpec(Config):  # what a probe says of itself, as data
    offers: tuple[str, ...]


class LoadConfig(Config):  # an unknown key is refused, by its path
    rate: int = 10


class Load:
    """Sends requests at a fixed rate."""

    def __init__(self, config: LoadConfig) -> None:
        self.rate = config.rate


registry = Registry()
registry.add_point("acme.probe", declares=ProbeSpec, must_declare=True)
registry.register(
    "acme.probe",
    "acme.v1.probe.load",
    Load,
    config=LoadConfig,
    declares=ProbeSpec(offers=("load",)),
)
registry.close()  # nothing is registered after this

probe = registry.create("acme.probe", "acme.v1.probe.load", {"rate": 50})
assert probe.rate == 50
assert registry.entry("acme.probe", "acme.v1.probe.load").declares.offers == ("load",)
```

A registry starts with no point: each is declared by whoever owns it, named under its own
root (`acme.probe`).

| Method of `Registry(*, scope=None, schema_help=None)` | Behaviour |
|---|---|
| `add_point(point, *, port=None, declares=None, must_declare=False)` | Declares a point, owned by the origin declaring it. `port` is a Protocol whatever is registered there must keep: its methods, and on what is built its attributes; `declares` a pydantic model, the type of what an entry there says of itself, which every entry must with `must_declare`. `ConfigError` when another origin or the host owns the point, or the extension loading did not declare it. At a point the session does not read, declares nothing |
| `register(point, type_url, build, *, config=None, needs=(), summary="", stability="beta", drives=(), declares=None)` | Registers `build(validated_config, **needs)`, or `build(**needs)` with no `config`. Without a `summary`, a class's is the first line of its docstring. `ConfigError` for an undeclared point, a type URL that is not one or has no version, a `config` type that lets an unknown key through (`extra` is not `forbid`), a class that does not keep the point's port (naming each member it lacks), a `declares` that is not what the point asks for, a point the extension loading did not declare, or a type URL registered already there (naming both origins) unless its namespace's owner takes it. At a point the session does not read, registers nothing |
| `entry(point, type_url)`, `entries(point=None)`, `(point, type_url) in registry` | One `Entry` (`NotFoundError` lists what is registered), every one sorted, and whether one is there |
| `create(point, type_url, config=None, *, needs=None, where="")` | Validates `config` and builds the entry with the needs it declared. `ConfigError` for a need `needs` does not hold (`details["needs"]`), an invalid config (each problem a key path under `where`), or a build that does not keep the point's port |
| `load(extensions)` | Loads each `Extension` that declares a point the session reads, in name order |
| `close()` | Takes no more registrations. One made after is a `ConfigError` naming the module that made it |
| `points()`, `failures()`, `serves(point)` | Every `Point` by name; every `Failure`; whether the session reads `point` |

`scope` is the points the session reads (`None`: every point): a declaration of or a registration
at any other is ignored, so an extension that serves two owners' points loads in a session of either.
`schema_help` is where the host shows an entry's config schema, in its own words with
`{type_url}` for the entry's; it is the `fix` of a config that is refused.

`Entry` (frozen) holds what was registered: `point`, `type_url`, `build`, `config`, `needs`,
`summary`, `stability`, `drives` (the distributions it drives, by their installed names),
`declares`, and `origin`, the top-level package that registered it (`(direct)` for code that
called `register` itself). `entry.validated(config, *, where="")` is the config as the entry's
own type, with nothing built: a caller asks that object what the entry would do under it.

**What a point's entries declare is data**: a pydantic model, the same for every config. What
depends on the config is a method of the config's type.

**Owners.** A point under an origin's name (`acme.probe`) belongs to that origin whoever declared
it first; any other belongs to whoever declared it first. A point the host declared itself, by calling
`add_point`, is the host's whatever its name, and an extension that declares it is refused: a host
leaves a component's points to that component's `register`. An origin owns the type URLs whose root
segment is its own name (`acme` owns `acme.*`): when two extensions register one, the owner keeps
it whichever loads first. Whoever took what another owns is quarantined whole, and the extensions
given with it load again without it, as if it had not been installed. Code calling the registry
directly is trusted as the owner.

**Quarantine.** An extension registers all or nothing: when its `register` raises, importing
included, none of its entries or points stay, the failure is recorded, and the rest load. One that
registers at a point nobody has declared yet is tried again after the others, for as long as a
pass loads any.

## Discovery

An installed package registers through the `gnx.extensions` entry-point group:

```toml
[project.entry-points."gnx.extensions"]
"acme.acme.probe" = "acme.extension:register"
"acme.component" = "acme.extension:register"
```

An entry point's name is its extension's top-level package, a dot, and a point it registers at or
declares; its value is `register(registry) -> None`. The entry points naming one `register` are one
extension. The names are read from installed metadata, so `load_extensions(registry)` imports only
the extensions that declare a point the session reads, and one that registers at a point it did not
name is quarantined, the message giving the line to add.

**An extension's origin is its top-level package**, by its normalized name (`acme-tools`), accepted
only when the distribution declaring the entry point alone installs that package: its installed
record lists the file Python would import as it, or, for an editable install, its `.pth` file lists
the directory holding it (a `.pth` file with any line that is not a plain absolute directory shows
nothing). Any other is refused unimported and recorded among the failures under
`distribution:<name>`, of every session whatever points it reads, and so is a distribution whose entry
points cannot be read or are in the group's old name. One wheel installing several packages gives each
its own origin.

`installed_extensions()` lists them without loading any. `gnx.installed.distribution_of(package)` is
the one distribution that installs a package by that rule, or `None`.

## Type URLs

Everything is registered and typed under a type URL: dot-separated segments, each lowercase
kebab-case (`[a-z0-9]+(-[a-z0-9]+)*`), compared by equality and never dereferenced.

- `/` is not part of the grammar.
- One of slick's component-kind names (`capability`, `skill`, `flow`, `agent`) is never a whole
  segment, and `slick.*` is reserved.
- What is registered carries one version segment (`v1`, `v1alpha1`, `v2beta1`) after at least one
  namespace segment and before the resource.

| Name | Behaviour |
|---|---|
| `is_type_url(url)` | whether `url` is valid under the grammar |
| `check_type_url(url, *, where="")` | `url`, or a `ConfigError` saying why it is not one |
| `parse_type_url(url, *, where="")` | a `TypeUrl(namespace, version, resource)`; `ConfigError` when there is no version |
| `versioned_problem(url)` | why `url` is not a versioned type URL, or `None` |
| `type_url(namespace, version, resource)` | builds and validates one; an `int` version becomes `v<N>` |

```python
from gnx.type_urls import is_type_url, parse_type_url, type_url

assert type_url("acme", 1, "probe.load") == "acme.v1.probe.load"
assert parse_type_url("acme.v1.probe.load").resource == "probe.load"
assert not is_type_url("acme.v1/probe")  # '/' is not part of the grammar
```

## Typed configuration

A **source** reads plain data and knows nothing of types; the **loader** validates it as the
caller's pydantic type, once, and reports every problem.

```python
from typing import Annotated

from gnx.config import BesideFile, Config
from gnx.files import load, load_each


class Probe(Config):
    id: str


class Experiment(Config):
    name: str
    probes: Annotated[str, BesideFile()]  # a relative path is read from beside the file


def read(path: str) -> tuple[Experiment, tuple[Probe, ...]]:
    experiment = load(Experiment, path)
    return experiment, load_each(Probe, experiment.probes, key="id", name_from_file=True)
```

- **`Config`** is the base of a config type: frozen, and a key it does not have is refused.
- A **location** is a path, a folder or file inside an installed package
  (`importlib.resources.files("acme") / "kinds"`), or an open text stream, read as YAML.
- A **YAML file** is its mapping; a key written twice in one is a `yaml_syntax` problem. A **markdown
  file** is its frontmatter mapping with the text after it, exactly as written, under the key `body`,
  which the frontmatter may not have; with no frontmatter it is all body. A field takes it
  by alias (`prompt: str = Field("", alias="body")`).
- `load(model, location)` reads one document: nothing there is a `NotFoundError`, a folder a problem.
- `load_each(model, *locations, key="name", name_from_file=False, suffixes=(".yaml", ".yml",
  ".md"))` reads every file in each folder, in name order. A repeat of `key` is a `name_taken`
  problem naming both files; `name_from_file` fills `key` from the file's stem. One unreadable file
  hides nothing.
- `Loader(source).merge(sections, locations, *, fix=None)` layers documents as tiers, later ones
  winning: mappings merge key by key, anything else is replaced. A section with nothing under it
  (`acme:`, null in YAML) sets nothing, so it does not undo an earlier tier; one that is anything else
  but a mapping is a `wrong_shape` problem. Which files are tiers is the
  caller's to say, and so is a `fix` that names a command.
- **Markers** on a model's top-level fields: `BesideFile()` resolves a relative path against the
  folder of the file that wrote it; `Accumulate()` keeps a list from every tier.
- **Any source.** `Loader(source)` takes any `DocumentSource`: `document(location)`,
  `documents(location, suffixes)` and `beside(document, path)`.

## Problems and errors

A `Problem` is one thing wrong: `path` (dotted from the document's root), `kind`, `message`, `fix`,
`allowed` (the legal values where the set is closed), `got` (what was written, when it is a scalar)
and `source` (the file, when it is not the one the command was given). `document()` is its JSON.
`PROBLEM_KINDS` are the kinds the capability tools share; a component adds its own, and a consumer
tolerates one it does not know. `from_validation_error(error)` turns pydantic's errors into them.
A validator that raises a `PydanticCustomError` whose type is one of `PROBLEM_KINDS` gives the problem
that kind, and its context's `allowed` and `fix`.

Every error raised on purpose is a `GnxError`: `message`, `kind`, `fix`, `problems`, `complete`
(false when checking stopped before every problem was found) and `details`. `payload(schema)` is
the error envelope the tools agree on, under the tool's own schema. `ConfigError` (kind `config`,
also a `ValueError`) and `NotFoundError` (kind `not_found`, also a `KeyError`) are the two raised
here. Each component derives its own errors from `GnxError`, and which exit code a kind has is its
command's to say.

## Conformance

`gnx.testing.DocumentSourceConformance` is what every document source does, as tests: mix it into a
test class, define `source()`, `present()` (a location with a document) and `absent()`, and pytest
runs it. Each failure is an `AssertionError` saying what was promised.
