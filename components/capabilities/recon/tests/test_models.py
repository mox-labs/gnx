"""Tests for domain models — validation, defaults, edge cases."""

from typing import Any

import pytest
from pydantic import ValidationError

from recon.core.domain.models import (
    AuthConfig,
    CollectorEntry,
    RateLimitConfig,
    ReconConfig,
    SourceEntry,
)
from tests.recon_fakes import collector_entry


class TestAuthConfig:
    def test_defaults(self) -> None:
        auth = AuthConfig()
        assert auth.header == ""
        assert auth.param == ""
        assert auth.token == "" and auth.headers_helper is None

    def test_header_auth(self) -> None:
        auth = AuthConfig(header="x-api-key", token="env:S2_API_KEY")
        assert auth.header == "x-api-key"

    def test_param_auth(self) -> None:
        auth = AuthConfig(param="api_key", token="env:OPENALEX_API_KEY")
        assert auth.param == "api_key"


class TestSourceEntry:
    def test_the_documented_defaults(self) -> None:
        """The skill's mission schema states these; a mission that sets neither relies on
        them: 60 s a send, a 50,000,000-byte body."""
        source = SourceEntry(name="s", url="https://x.test")
        assert (source.timeout, source.max_bytes) == (60.0, 50_000_000)

    def test_minimal(self) -> None:
        src = SourceEntry(name="test", url="https://example.com")
        assert src.type == "api"
        assert src.auth == AuthConfig()
        # Changed requirement (ruling R12): a source whose limits recon does not know is sent
        # one request a second, none saved up.
        assert (src.rate_limit.rps, src.rate_limit.burst) == (1.0, 1)

    def test_full(self) -> None:
        src = SourceEntry(
            name="s2",
            type="api",
            url="https://api.semanticscholar.org",
            auth=AuthConfig(header="x-api-key", token="env:S2_API_KEY"),
            rate_limit=RateLimitConfig(rps=0.33, burst=1),
            user_agent="test/1.0",
        )
        assert src.rate_limit.rps == 0.33
        assert src.user_agent == "test/1.0"

    def test_local_type(self) -> None:
        src = SourceEntry(name="tokio", type="local", url="/Users/dev/oss/tokio")
        assert src.type == "local"

    @pytest.mark.parametrize(
        ("fields", "named"),
        [
            ({"rate_limit": {"rps": 0}}, "rps"),
            ({"rate_limit": {"rps": -1}}, "rps"),
            ({"rate_limit": {"burst": 0}}, "burst"),
            ({"rate_limit": {"burst": -2}}, "burst"),
            ({"timeout": 0}, "timeout"),
            ({"timeout": -5}, "timeout"),
        ],
    )
    def test_a_bound_that_cannot_be_kept_is_refused(
        self, fields: dict[str, Any], named: str
    ) -> None:
        """Regression: ``rps: 0`` divided by zero on a request, ``burst: 0`` waited forever
        for a token no bucket that holds none can give, and a negative timeout was accepted."""
        with pytest.raises(ValidationError, match=named):
            SourceEntry(name="s", url="https://x", **fields)


class TestCollectorEntry:
    def test_cli(self) -> None:
        entry = collector_entry(
            name="grep",
            type="cli",
            run="rg --json '{pattern}'",
            patterns=["fixme", "todo"],
        )
        assert entry.type == "cli"
        assert entry.source is None

    def test_api(self) -> None:
        entry = collector_entry(
            name="search",
            type="api",
            source="s2",
            endpoint="/paper/search",
            params={"query": "transformer attention", "limit": "20"},
            extract="data",
            normalize={"title": "title", "authors": "authors.*.name"},
        )
        assert entry.source == "s2"
        assert entry.normalize is not None
        assert len(entry.normalize) == 2

    def test_type_is_an_open_string(self) -> None:
        """Collector types are extensions: whether one is installed is a plan-time check
        against the entry-point group (test_plan.py), not a closed Literal here."""
        assert CollectorEntry(name="x", type="sql").type == "sql"

    def test_type_url_defaults_to_records(self) -> None:
        assert CollectorEntry(name="x", type="cli").type_url == "recon.v1.records"

    @pytest.mark.parametrize(
        "value",
        [
            "acme.papers.v2.search-hit",
            "recon.v1.records",
            "x.v10.a-b-c",
            "acme-tools.v1.records",
            "acme.v1beta1.records",
            "acme.v1.mail.message",
        ],
    )
    def test_type_url_is_any_versioned_type_url_of_gnx_s(self, value: str) -> None:
        """Regression: recon judged it by a grammar of its own, so the kind of an installed
        package's (``acme-tools``) could not be what a table's records are."""
        assert CollectorEntry(name="x", type="cli", type_url=value).type_url == value

    @pytest.mark.parametrize(
        "value",
        [
            "recon.v1/records",  # slash form
            "recon/v1/records",
            "recon.records",  # no version
            "v1.records",  # empty namespace
            "recon.v1",  # version-terminal
            "recon.v0.records",  # versions start at 1
            "acme.v1.agent",  # a component kind's name
            "Recon.v1.records",  # uppercase namespace
            "recon.v1.Records",  # resource not kebab
            "recon.v1.search_hit",  # underscore
        ],
    )
    def test_type_url_rejects_everything_else(self, value: str) -> None:
        with pytest.raises(ValidationError, match="not a type_url"):
            CollectorEntry(name="x", type="cli", type_url=value)


class TestReconConfig:
    def test_minimal(self) -> None:
        config = ReconConfig(
            collectors=[
                collector_entry(name="test", type="cli", run="echo hi"),
            ]
        )
        assert config.catalog == []
        assert len(config.collectors) == 1

    def test_from_yaml_dict(self) -> None:
        """Simulates loading from YAML."""
        raw = {
            "catalog": [
                {"name": "s2", "url": "https://api.semanticscholar.org/graph/v1"},
            ],
            "collectors": [
                {
                    "name": "s2-search",
                    "type": "api",
                    "source": "s2",
                    "endpoint": "/paper/search",
                    "params": {"query": "test"},
                    "extract": "data",
                    "normalize": {"title": "title"},
                },
            ],
        }
        config = ReconConfig.model_validate(raw)
        assert config.catalog[0].name == "s2"
        assert config.collectors[0].normalize == {"title": "title"}

    def test_no_collectors_fails(self) -> None:
        with pytest.raises(ValidationError):
            ReconConfig.model_validate({"catalog": []})

    def test_collectors_only(self) -> None:
        """No catalog needed for CLI collectors."""
        config = ReconConfig.model_validate(
            {
                "collectors": [
                    {"name": "local", "type": "cli", "run": "ls"},
                ],
            }
        )
        assert config.catalog == []

    def test_local_sources(self) -> None:
        """Local sources for CLI fan-out."""
        config = ReconConfig.model_validate(
            {
                "catalog": [
                    {"name": "repo-a", "type": "local", "url": "/tmp/a"},
                    {"name": "repo-b", "type": "local", "url": "/tmp/b"},
                ],
                "collectors": [
                    {"name": "scan", "type": "cli", "run": "echo hello"},
                ],
            }
        )
        assert len(config.catalog) == 2
        assert config.catalog[0].type == "local"
