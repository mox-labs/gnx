"""The ``api-fuzz`` probe: one Schemathesis run against the subject's URL, as one campaign.

Schemathesis reads the API's own specification (OpenAPI or GraphQL), sends requests made from
it, and holds each answer to ``checks``. ix reads its JSON report and the crash file it writes
for each different failure, never its terminal text. Each crash is then sent again by
``schemathesis replay``, in a new process, and counts when the check fails again. It is sent to
the same service, as the search left it: only the subject could start it afresh.

**Requests go to the subject and nowhere else.** Left to itself Schemathesis sends them where
the specification is served, and for one in a file asks where; ``--origin`` gives the subject's
scheme, host and port, to which the path the specification's servers name is added.

**Nothing is kept between campaigns.** The example database is off, and the cache Schemathesis
keeps, its crash files included, is in the campaign's scratch directory.

**A credential is never written.** The subject's headers reach Schemathesis through its
configuration file as the names of variables, which it reads from its own environment, and each
is among the names it hides in what it writes.

Whose failure: a run that ends in an error (no specification, no answer), that stopped early,
that tested no operation, or that counts a failure and writes no crash file is the harness's.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlsplit

from gnx.config import Config
from pydantic import Field

from ix.adapters._out.fuzz.campaigns import (
    BACKSTOP_S,
    campaign_seed,
    clipped,
    fails_again,
    limited,
    record,
    scratch,
)
from ix.adapters._out.processes import Ended, run_to_end, startable, without_secrets
from ix.extension import (
    Campaign,
    Counterexample,
    Duration,
    Files,
    HarnessError,
    Requirement,
    Within,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from ix.extension import Launcher, Target

#: What ``schemathesis run`` and ``replay`` exit with when a check failed; anything but this and
#: 0 is an error of its own.
FAILED = 1


class ApiFuzzConfig(Config):
    """The ``api-fuzz`` probe's options."""

    spec: Annotated[str, Files(), Within("cwd")] = Field(
        description="the API's OpenAPI or GraphQL specification: the URL it is served at "
        "({url}/openapi.json), or a file relative to cwd. Requests go to the subject's url, "
        "never to a server the specification names"
    )
    checks: str = Field(
        default="not_a_server_error",
        description="what each answer is held to, by Schemathesis's names, separated by spaces; "
        "all is every one it has, some of which fail on an API that is only loosely described",
    )
    max_examples: int = Field(
        default=100,
        ge=1,
        description="the campaign's effort: how many requests Schemathesis makes for each "
        "operation, at most, beside the boundary values it always tries",
    )
    schemathesis: Annotated[str, Within("cwd")] = Field(
        default="schemathesis",
        description="the program: on PATH, or a path relative to cwd",
    )
    cwd: str = Field(
        default=".",
        description="the directory spec and schemathesis are relative to, itself relative to the "
        "experiment. A schemathesis.toml there is not read: what a campaign does is in this file",
    )
    timeout: Duration = Field(
        default=600.0,
        description="how long the campaign may take, the replay of what it finds included; one "
        "that runs past it was not carried out (timeout)",
    )

    def at(self, written: str) -> str:
        """``written`` from anywhere: a campaign runs in a directory of its own."""
        return written if "://" in written else str(Path(self.cwd, written))

    @property
    def program(self) -> str:
        named = Path(self.schemathesis).name == self.schemathesis
        return self.schemathesis if named else self.at(self.schemathesis)


class ApiFuzzProbe:
    """One Schemathesis run: see the module docstring. A :class:`~ix.extension.Preflight`:
    Schemathesis can be started here."""

    def __init__(self, config: ApiFuzzConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher

    def requirements(self, *, base: str) -> list[Requirement]:
        config = self._config
        found = startable(config.schemathesis, base=base, cwd=config.cwd)
        if found is None or found.holds:
            return [] if found is None else [found]
        return [
            Requirement(
                need=found.need,
                holds=False,
                why=found.why,
                fix="install it in an environment of its own (`uv tool install schemathesis`), or "
                "name the program's path as schemathesis, relative to cwd",
            )
        ]

    def budget_s(self) -> float:
        return self._config.timeout + BACKSTOP_S

    async def apply(self, target: Target, *, seed: int) -> dict[str, Campaign]:
        async with limited(self._config.timeout):
            return await self._campaign(target, campaign_seed(seed))

    async def _campaign(self, target: Target, seed: int) -> dict[str, Campaign]:
        config = self._config
        headers = {str(k): str(v) for k, v in (target.facets.get("headers") or {}).items()}
        # A tool may repeat a token without the word before it (`Bearer`).
        hidden = [*headers.values(), *(value.rpartition(" ")[2] for value in headers.values())]
        address = urlsplit(str(target.facets["url"]))
        with scratch(seed) as (own, env):
            settings = own / "schemathesis.toml"
            settings.write_text(_settings(own, headers), encoding="utf-8")
            env |= {f"IX_HEADER_{at}": value for at, value in enumerate(headers.values())}
            env["HYPOTHESIS_STORAGE_DIRECTORY"] = str(own / "hypothesis")

            async def schemathesis(*arguments: str) -> Ended:
                return await run_to_end(
                    self._launcher,
                    [config.program, "--config-file", str(settings), "--no-color", *arguments],
                    cwd=str(own),
                    env=env,
                    timeout_s=config.timeout,
                )

            report = own / "report.json"
            ended = await schemathesis(
                "run",
                config.at(config.spec),
                *("--origin", f"{address.scheme}://{address.netloc}"),
                *("--checks", ",".join(config.checks.split())),
                *("--max-examples", str(config.max_examples)),
                *("--seed", str(seed)),
                *("--generation-database", "none"),
                *("--report", "json", "--report-json-path", str(report)),
            )
            said = without_secrets((ended.stderr or ended.stdout).strip()[-600:], hidden)
            seen = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else {}
            _searched(seen, ended.code, said)
            found = []
            for crash in sorted((own / "cache" / "crashes").rglob("*.json")):
                if crash.name == "manifest.json":
                    continue
                held = json.loads(crash.read_text(encoding="utf-8"))
                sent = ("replay", "--keep", "--url", _base(held), str(crash))

                async def replay(sent: tuple[str, ...] = sent) -> bool:
                    again = await schemathesis(*sent)
                    if again.code not in (0, FAILED):
                        said = without_secrets(again.stdout.strip()[-600:], hidden)
                        raise HarnessError(
                            "replay_failed", f"a failure could not be sent again: {said}"
                        )
                    return again.code == FAILED

                found.append(_counterexample(held, hidden, repeated=await fails_again(replay)))
        failures = int(seen["test_cases"]["unique_failures"])
        if not found and (failures or ended.code):
            raise HarnessError(
                "tool_failed",
                f"schemathesis exited {ended.code} (unique failures: {failures}) and kept no "
                f"request that failed, so none could be sent again: {said}",
            )
        return record(
            tool="schemathesis",
            version=str(seen.get("schemathesis_version", "")),
            seed=seed,
            inputs_tried=int(seen["test_cases"]["generated"]),
            distinct_failures=failures,
            counterexamples=found,
            notes=[
                f"schemathesis warned {name} of {', '.join(map(str, about))}"
                for name, about in (seen.get("warnings") or {}).items()
                if about
            ],
        )


def _settings(own: Path, headers: Mapping[str, str]) -> str:
    """Schemathesis's configuration for one campaign, as TOML (a JSON string is one of its
    strings): where it keeps its cache, and the subject's headers by the variables that hold
    their values, each hidden in what it writes."""
    given = ", ".join(
        f"{json.dumps(name)} = {json.dumps(f'${{IX_HEADER_{at}}}')}"
        for at, name in enumerate(headers)
    )
    lines = [f"headers = {{ {given} }}"] if headers else []
    lines += ["[cache]", f"directory = {json.dumps(str(own / 'cache'))}"]
    if headers:
        hidden = json.dumps([name.lower() for name in headers])
        lines += ["[output.sanitization]", f"keys-to-sanitize = {hidden}"]
    return "\n".join(lines) + "\n"


def _searched(seen: Mapping[str, Any], code: int, said: str) -> None:
    """Raise :class:`HarnessError` unless the run searched: it wrote its report, ran to its own
    end, met no error and tried something."""
    if not seen:
        raise HarnessError("tool_failed", f"schemathesis exited {code} with no report: {said}")
    errors = [str(error.get("title")) for error in seen.get("errors") or ()]
    if errors or not seen.get("complete") or seen.get("stop_reason") != "completed":
        why = ", ".join(errors) or f"it stopped early ({seen.get('stop_reason')})"
        raise HarnessError("tool_failed", f"schemathesis could not finish its run: {why}: {said}")
    if not seen["test_cases"]["generated"]:
        raise HarnessError("no_inputs", f"schemathesis sent no request it made: {said}")


def _counterexample(
    crash: Mapping[str, Any], hidden: Iterable[str], *, repeated: bool
) -> Counterexample:
    """One crash file as a person reads it: the check that failed, on the request that made it
    fail, and the command that sends it again."""
    last = crash["sequence"][-1]
    failed = [check for check in last["checks"] if check["status"] == "failure"]
    names = ", ".join(check["name"] for check in failed)
    status = last["response"]["status_code"]
    return Counterexample(
        key=f"{crash['operation']}: {names}",
        input=clipped(f"{last['method']} {_path(last['url'])}{_body(last)}"),
        failure=clipped(f"{names} on {crash['operation']} (status {status})"),
        repeat=clipped(without_secrets(crash["code_sample"], hidden)),
        repeated=repeated,
    )


def _base(crash: Mapping[str, Any]) -> str:
    """Where a crash's requests went, which its file holds only for a specification that was
    served: the address of the operation without the operation's own path."""
    last = crash["sequence"][-1]
    return str(last["url_template"]).removesuffix(str(last["path"]))


def _path(url: str) -> str:
    parts = urlsplit(url)
    return parts.path + (f"?{parts.query}" if parts.query else "")


def _body(step: Mapping[str, Any]) -> str:
    body = step["case_body"]
    return "" if body["encoding"] == "none" else f" with body {json.dumps(body.get('value'))}"
