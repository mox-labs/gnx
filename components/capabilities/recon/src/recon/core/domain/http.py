"""HTTP in the domain: the HttpResponse value object, the Requester and Post ports, and how a
request is reported.

Adapters construct HttpResponse from httpx2.Response (or any transport); collectors consume
only the domain type and talk to the network only through a Requester. httpx2 stays in one
adapter module.

A request is reported in two places, a ``recon.http.request`` span's ``url.full`` and a
plan's runs, and both redact it the one way :func:`reported_url` does.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Protocol
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel

from recon.core.domain.capture import redact_query_params

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from recon.core.domain.models import SourceEntry

#: What a redacted part of a reported request reads, as OpenTelemetry's conventions write it.
REDACTED = "REDACTED"

#: Query parameters whose values OpenTelemetry's conventions (semconv v1.44.0) say to redact
#: from ``url.full``: signed-URL signatures and credentials.
SIGNATURE_PARAMS = ("X-Amz-Signature", "X-Amz-Credential", "X-Amz-Security-Token", "sig",
                    "X-Goog-Signature")  # fmt: skip


def reported_url(url: str, auth_param: str = "") -> str:
    """``url`` as recon reports it: user information, the source's ``auth.param`` and the
    conventions' signature parameters :data:`REDACTED`."""
    parts = urlsplit(url)
    if "@" in parts.netloc:
        host = parts.netloc.rpartition("@")[2]
        url = urlunsplit(parts._replace(netloc=f"{REDACTED}:{REDACTED}@{host}"))
    return redact_query_params(url, [auth_param, *SIGNATURE_PARAMS], REDACTED)


class HttpResponse(BaseModel, frozen=True):
    """The minimal HTTP shape collectors need.

    `body` is raw bytes so binary content (PDFs, images) flows through
    without forced text decoding. `text` is the decoded string, eagerly
    resolved so it is safe to read multiple times.
    """

    status_code: int
    headers: dict[str, str]
    body: bytes
    text: str
    url: str
    content_type: str


#: What a followed body gives in place of a line longer than its ``max_line``: a newline,
#: which no line holds, so it cannot be mistaken for one.
LONG_LINE: Final = "\n"


class LiveBody(Protocol):
    """A response body read as it arrives: its lines, in order, each without its line end,
    for as long as the server sends (a body that never ends, as server-sent events' does).
    Iterating raises CollectionError when the connection breaks off (``transient``), or a line
    is longer than the source's ``max_bytes`` (``run_failed``); a body followed with a
    ``max_line`` gives :data:`LONG_LINE` instead for a line longer than that, let go as it
    arrives, never held. It ends when the server ends the body, or when :meth:`close` is
    called."""

    def __iter__(self) -> Iterator[str]: ...

    def close(self) -> None:
        """End the read in progress, from any thread: the iteration ends at once."""
        ...


class Requester(Protocol):
    """The port: given a source + HTTP parameters, return an HttpResponse.

    Rate limiting and retries are the Requester's responsibility, not the collector's.
    A failure raises CollectionError whose ``kind`` is ``transient`` (429, 5xx, transport
    errors, after retries), ``auth`` (401, 403) or ``run_failed`` (any other status, or a
    body larger than the source's ``max_bytes``).

    A requester may have an optional member (:class:`~recon.core.domain.optional.
    SupportsFollow`, read only after ``isinstance`` says it has it), for a body that does
    not end: ``follow(source, url, *, params=None, headers=None)``, a context manager that
    sends one GET (drawing a token from the source's rate limit, timing out a connect or a
    read after the source's ``timeout``, and failing as :meth:`request` does on a status
    other than success) and gives its :class:`LiveBody`, closed when the block ends. It
    neither retries nor follows the body to its end: a stream's collector reconnects.
    """

    def request(
        self,
        source: SourceEntry,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = ...,
        headers: dict[str, str] | None = ...,
        json_body: dict[str, Any] | None = ...,
    ) -> HttpResponse: ...

    def get(
        self,
        source: SourceEntry,
        url: str,
        *,
        headers: dict[str, str] | None = ...,
    ) -> HttpResponse: ...


#: The names of this machine that a POST may go to in clear.
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


def post_refusal(url: str) -> str | None:
    """Why recon sends no POST to ``url``, or None when it does: what is sent is a source's
    content, so it leaves this machine encrypted or not at all. Never quotes ``url``, which may
    hold a credential."""
    if " " in url or not url.isprintable():  # which urlsplit drops, and the client refuses
        return "it holds a space, a line break or another character no URL holds"
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port  # raises for one that is no port
    except ValueError:
        return "it is not a URL"
    if not host:
        return "it names no host"
    if "@" in parts.netloc:
        return "it holds a user name or password, and a mission never holds a credential"
    if parts.scheme == "https" or (parts.scheme == "http" and host in LOOPBACK):
        return None
    return f"it is neither https nor http to this machine ({', '.join(sorted(LOOPBACK))})"


@dataclass(frozen=True)
class Reply:
    """What answered a :class:`Post`: its status, and for one that is not 2xx the start of its
    body, the receiver's own text."""

    status: int
    said: str = ""


class Post(Protocol):
    """The port of one HTTP POST, sent once: for a deliverer, whose failed attempt recon gives
    again itself, where a :class:`Requester` retries and follows redirects for a source."""

    def __call__(
        self, url: str, body: bytes, headers: Mapping[str, str], *, timeout_s: float
    ) -> Reply:
        """The reply to ``body`` sent to ``url``, which :func:`post_refusal` must not refuse.
        A redirect is a reply like any other, never followed. It all takes at most
        ``timeout_s`` seconds, looking the host up included, and reads a bounded part of the
        reply. Raises CollectionError: ``config`` for a URL refused, ``transient`` when no
        reply came in time; neither quotes more of the URL than its origin."""
        ...
