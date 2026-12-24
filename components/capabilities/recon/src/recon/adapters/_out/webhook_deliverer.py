"""The ``webhook`` deliverer: each delivery POSTed as JSON to the URL the config names.

The request follows the Standard Webhooks scheme (https://www.standardwebhooks.com), so a
receiver checks it with a library that exists: ``webhook-id`` is the delivery's id, the same when
one is given again, so a receiver drops what it has seen by it; ``webhook-timestamp`` is when it
was sent; and ``webhook-signature`` is ``v1,`` and the base64 of the HMAC-SHA256 of
``<id>.<timestamp>.<body>``. The URL is the config's alone, and nothing of a row is in it or in a
header. How the request is sent, and what is refused, is the ``post`` need's.

The signing key is read each time it signs and kept nowhere: an error says which key of the
config names it, never what was read.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
from typing import TYPE_CHECKING, Any

from gnx.config import Config
from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from recon.core.domain.credentials import env_name, reference
from recon.core.domain.deliverer import Delivered, Uses
from recon.core.domain.errors import CollectionError
from recon.core.domain.http import post_refusal

if TYPE_CHECKING:
    from recon.core.domain.clock import Clock
    from recon.core.domain.credentials import Credentials
    from recon.core.domain.documents import Delivery
    from recon.core.domain.http import Post

#: How the scheme writes a signing key, and the fewest bytes of one.
_SECRET_PREFIX = "whsec_"
_KEY_BYTES = 24


class WebhookConfig(Config):
    """The keys a ``webhook`` deliverer takes."""

    url: str = Field(
        description="where each delivery is POSTed: an https URL, or an http one of this machine"
    )
    secret: str | None = Field(
        default=None,
        description="where the key that signs each request is (env:NAME or file:PATH); without "
        "one, requests go unsigned, and a receiver cannot tell they are recon's",
    )

    @field_validator("url")
    @classmethod
    def _one_recon_posts_to(cls, value: str) -> str:
        if (refused := post_refusal(value)) is not None:
            raise PydanticCustomError(
                "url_refused",
                "{refused}",
                {"refused": refused, "fix": "name an https URL, or an http one of this machine"},
            )
        return value

    @field_validator("secret")
    @classmethod
    def _a_reference(cls, value: str | None) -> str | None:
        if value is not None and reference(value) is None:
            raise PydanticCustomError(
                "secret_literal",
                "a secret is a reference, never the secret itself",
                {"fix": "secret: env:NAME (a variable recon reads) or secret: file:PATH"},
            )
        return value


class WebhookDeliverer:
    def __init__(self, *, post: Post, credentials: Credentials, clock: Clock) -> None:
        self._post = post
        self._credentials = credentials
        self._clock = clock

    def uses(self, settings: WebhookConfig) -> Uses:
        named = env_name(settings.secret or "")
        return Uses(env={named: "secret"} if named else {})

    def deliver(
        self, delivery: Delivery, settings: WebhookConfig, *, timeout_s: float
    ) -> Delivered:
        body = json.dumps(delivery.document()).encode("ascii")
        sent_at = str(int(self._clock.now().timestamp()))
        headers = {
            "content-type": "application/json",
            "webhook-id": delivery.id,
            "webhook-timestamp": sent_at,
        }
        if settings.secret is not None:
            signed = f"{delivery.id}.{sent_at}.".encode() + body
            digest = hmac.digest(self._key(settings.secret), signed, "sha256")
            headers["webhook-signature"] = f"v1,{base64.b64encode(digest).decode()}"
        reply = self._post(settings.url, body, headers, timeout_s=timeout_s)
        if 200 <= reply.status < 300:
            return Delivered(True)
        return Delivered(False, f"the receiver answered HTTP {reply.status}: {reply.said or '-'}")

    def _key(self, secret: str) -> bytes:
        """The signing key ``secret`` names, as it is now. A row is never sent unsigned for
        want of it."""
        written = self._credentials.resolve(secret, "secret")
        if not written:
            raise CollectionError(
                f"secret: {secret} names nothing that is set, so the row was not sent",
                kind="config",
                fix=f"set what {secret} names where recon runs (a scheduled tick has the "
                "scheduler's environment, not your shell's: name a file:PATH for one)",
            )
        try:
            key = base64.b64decode(written.removeprefix(_SECRET_PREFIX), validate=True)
        except binascii.Error:
            key = b""
        if not written.startswith(_SECRET_PREFIX) or len(key) < _KEY_BYTES:
            raise CollectionError(
                f"secret: what {secret} holds is not a signing key ({_SECRET_PREFIX} and the "
                f"base64 of {_KEY_BYTES} random bytes or more), so the row was not sent",
                kind="config",
                fix=f'make one: echo "{_SECRET_PREFIX}$(openssl rand -base64 32)", and give the '
                "receiver the same",
            )
        return key


def register(registry: Any) -> None:
    """The ``webhook`` deliverer."""
    registry.register(
        "recon.deliverer",
        "recon.v1.deliverer.webhook",
        WebhookDeliverer,
        config=WebhookConfig,
        needs={"clock", "credentials", "post"},
        summary="one signed HTTP POST of each delivery to a URL",
    )
