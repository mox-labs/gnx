"""The ``webhook`` deliverer, against real HTTP servers on loopback: each row POSTed as the
``recon.v1.delivery`` document a command is given, signed as the Standard Webhooks scheme says,
under the retry and dead-letter rules every deliverer has; to https or this machine alone,
following no redirect, in bounded time, its secret in no output."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import socket
import sys
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import httpx2
import pytest
import yaml

import recon as recon_package
from recon.adapters._out.http_requester import post as send
from recon.adapters._out.system_clock import SystemClock
from recon.composition import load_plugins, root
from recon.core.application.plan import build_plan
from recon.core.domain.errors import CollectionError
from recon.core.domain.http import LOOPBACK, post_refusal
from tests.recon_fakes import FixedClock
from tests.test_changes import Inbox

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from recon.composition import Recon

post = partial(send, clock=SystemClock())
KEY = bytes(range(32))
SECRET = "whsec_" + base64.b64encode(KEY).decode()


class Receiver:
    """An HTTP server on loopback that records each request and answers as ``answer`` says:
    a status, headers and a body."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, str], bytes]] = []
        self.answer: Callable[[int], tuple[int, dict[str, str], bytes]] = lambda n: (204, {}, b"")
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["content-length"]))
                headers = {name.lower(): value for name, value in self.headers.items()}
                receiver.requests.append((self.path, headers, body))
                status, said, reply = receiver.answer(len(receiver.requests))
                self.send_response(status)
                for name, value in {**said, "content-length": str(len(reply))}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    made = Receiver()
    yield made
    made.server.shutdown()
    made.server.server_close()


def _mission(*deliver: dict[str, Any], **top: Any) -> dict[str, Any]:
    return {
        "catalog": [{"name": "mail", "url": "https://mail.test"}],
        "collectors": [{"name": "inbox", "type": "api", "source": "mail", "endpoint": "/m",
                        "extract": "items", "changes": {"key": ["id"]}, "retain": "all"}],
        "subscriptions": [{"name": f"s{i}", "output": "inbox", "deliver": each}
                          for i, each in enumerate(deliver)],
        **top,
    }  # fmt: skip


def _surveyed(
    project: Path, *deliver: dict[str, Any], env: dict[str, str] | None = None, n: int = 1
) -> Recon:
    """A mission delivering as ``deliver`` says, surveyed over ``n`` new messages."""
    (project / ".recon" / "m").mkdir(parents=True)
    (project / ".recon" / "m" / "config.yaml").write_text(yaml.safe_dump(_mission(*deliver)))
    inbox = Inbox()
    inbox.messages = [{"id": f"m{i}", "subject": f"subject {i}"} for i in range(n)]
    recon = root(env or {}, project=project, clock=FixedClock(), plugins=load_plugins(),
                 requester=lambda t, d, r: inbox)  # fmt: skip
    recon.observation.survey("m")
    return recon


def _hook(receiver: Receiver, **more: Any) -> dict[str, Any]:
    return {"type": "webhook", "url": receiver.url, **more}


def _error(recon: Recon) -> str:
    """Why the one row of the one subscription failed, delivered now."""
    [run] = recon.observation.deliver("m").deliveries
    assert run.delivered == 0 and run.failing is not None
    return run.failing.error


class TestARowIsPosted:
    def test_a_command_and_a_webhook_are_given_the_same_document(
        self, tmp_path: Path, receiver: Receiver
    ) -> None:
        script = tmp_path / "keep.py"
        script.write_text("import sys\nopen(sys.argv[1], 'ab').write(sys.stdin.buffer.read())\n")
        kept = tmp_path / "given.jsonl"
        command = {"type": "command", "command": sys.executable, "args": [str(script), str(kept)]}
        shared = {"fields": ["subject"], "max_per_tick": 2}
        recon = _surveyed(tmp_path, {**command, **shared}, _hook(receiver, **shared), n=5)
        document = recon.observation.deliver("m")
        assert [(r.delivered, r.coalesced) for r in document.deliveries] == [(2, 3), (2, 3)]
        assert document.warnings == []
        by_command = [json.loads(line) for line in kept.read_text().splitlines()]
        by_webhook = [json.loads(body) for _, _, body in receiver.requests]
        assert [d["kind"] for d in by_webhook] == ["change", "change", "summary"]
        assert by_webhook[0]["fields"] == {"subject": "subject 0"}
        for each in (*by_command, *by_webhook):
            each.pop("subscription")
        assert by_command == by_webhook

    def test_nothing_of_a_row_is_in_the_url_or_a_header(
        self, tmp_path: Path, receiver: Receiver
    ) -> None:
        _surveyed(tmp_path, _hook(receiver, fields=["subject"])).observation.deliver("m")
        [(path, headers, body)] = receiver.requests
        assert path == "/hook" and b"subject 0" in body
        assert set(headers) == {"host", "accept", "accept-encoding", "connection", "user-agent",
                                "content-type", "content-length", "webhook-id",
                                "webhook-timestamp"}  # fmt: skip
        assert headers["content-type"] == "application/json"
        assert headers["webhook-id"] == json.loads(body)["id"]
        assert not any("subject" in value or "m0" in value for value in headers.values())

    def test_a_row_given_again_has_the_same_id_and_is_set_aside_after_its_attempts(
        self, tmp_path: Path, receiver: Receiver
    ) -> None:
        receiver.answer = lambda n: (503, {}, b"down for repairs") if n <= 3 else (200, {}, b"ok")
        recon = _surveyed(tmp_path, _hook(receiver), n=2)
        kinds = []
        for _ in range(3):
            document = recon.observation.deliver("m")
            kinds += [w["kind"] for w in document.warnings]
            assert "down for repairs" not in json.dumps(document.warnings)
        assert kinds == ["delivery_failed", "delivery_failed", "delivery_dead_lettered"]
        ids = [headers["webhook-id"] for _, headers, _ in receiver.requests]
        assert ids[0] == ids[1] == ids[2] != ids[3], "the row after it goes on"
        dead = (tmp_path / ".recon" / "m" / "subscriptions" / "s0.dead.jsonl").read_text()
        assert json.loads(dead)["error"] == "the receiver answered HTTP 503: down for repairs"


class TestASignature:
    def _verified(self, receiver: Receiver) -> None:
        """As a receiver checks it, from the headers, the raw body and the key it was given."""
        [(_, headers, body)] = receiver.requests
        signed = b".".join([headers["webhook-id"].encode(), headers["webhook-timestamp"].encode(),
                            body])  # fmt: skip
        want = base64.b64encode(hmac.new(KEY, signed, hashlib.sha256).digest()).decode()
        assert headers["webhook-signature"] == f"v1,{want}"
        assert int(headers["webhook-timestamp"]) == int(FixedClock().now().timestamp())

    def test_the_body_and_its_time_are_signed_with_the_key_the_environment_holds(
        self, tmp_path: Path, receiver: Receiver
    ) -> None:
        hook = _hook(receiver, secret="env:HOOK_SECRET")
        recon = _surveyed(tmp_path, hook, env={"HOOK_SECRET": SECRET})
        assert recon.observation.deliver("m").deliveries[0].delivered == 1
        self._verified(receiver)

    def test_the_check_the_skill_gives_a_receiver_takes_it_and_nothing_else(
        self, tmp_path: Path, receiver: Receiver
    ) -> None:
        taught = recon_package.skill("subscriptions").split("```python\n")
        given: dict[str, Any] = {}
        exec(next(block for block in taught if "def is_recons" in block).split("```")[0], given)
        given["time"] = SimpleNamespace(time=FixedClock().now().timestamp)
        hook = _hook(receiver, secret="env:HOOK_SECRET")
        _surveyed(tmp_path, hook, env={"HOOK_SECRET": SECRET}).observation.deliver("m")
        [(_, headers, body)] = receiver.requests
        assert given["is_recons"](headers, body, SECRET)
        assert not given["is_recons"](headers, body + b" ", SECRET)
        given["time"] = SimpleNamespace(time=lambda: FixedClock().now().timestamp() + 3600)
        assert not given["is_recons"](headers, body, SECRET), "sent again an hour later"

    def test_a_file_of_the_mission_s_holds_it_for_a_scheduled_tick(
        self, tmp_path: Path, receiver: Receiver
    ) -> None:
        recon = _surveyed(tmp_path, _hook(receiver, secret="file:hook.key"))
        key = tmp_path / ".recon" / "m" / "hook.key"
        key.write_text(SECRET + "\n")
        key.chmod(0o644)
        assert "chmod 600" in _error(recon) and receiver.requests == []
        key.chmod(0o600)
        assert recon.observation.deliver("m").deliveries[0].delivered == 1
        self._verified(receiver)

    @pytest.mark.parametrize("held", [None, "", "hunter2-hunter2-hunter2-hunter2", "whsec_!!!!",
                                      "whsec_c2hvcnQ="])  # fmt: skip
    def test_a_row_is_never_sent_unsigned_for_want_of_a_key(
        self, tmp_path: Path, receiver: Receiver, held: str | None
    ) -> None:
        env = {} if held is None else {"HOOK_SECRET": held}
        recon = _surveyed(tmp_path, _hook(receiver, secret="env:HOOK_SECRET"), env=env)
        error = _error(recon)
        assert "env:HOOK_SECRET" in error and "not sent" in error and receiver.requests == []
        assert not held or held not in error

    def test_the_secret_is_in_no_document_error_or_file(
        self, tmp_path: Path, receiver: Receiver
    ) -> None:
        """A receiver that quotes everything it was sent never had the secret to quote."""
        receiver.answer = lambda n: (500, {}, repr(receiver.requests[-1][1]).encode())
        hook = _hook(receiver, secret="env:HOOK_SECRET", max_chars=5000)
        recon = _surveyed(tmp_path, hook, env={"HOOK_SECRET": SECRET})
        said = [json.dumps(recon.observation.plan("m").document())]
        for _ in range(3):
            said.append(json.dumps(recon.observation.deliver("m").document()))
        said.append(json.dumps(recon.observation.status("m").document()))
        said += [p.read_text(errors="replace") for p in tmp_path.rglob("*") if p.is_file()]
        assert any("env:HOOK_SECRET" in text for text in said) and "whsec" not in "".join(said)
        assert SECRET.removeprefix("whsec_") not in "".join(said)

    def test_a_secret_written_where_its_reference_goes_is_refused_and_not_quoted(self) -> None:
        for key in ("secret", "secrte"):
            hook = {"type": "webhook", "url": "https://hooks.test/x", key: SECRET}
            plan = build_plan(_mission(hook), load_plugins(), {})
            [problem] = plan.problems
            assert problem.path == f"subscriptions.0.deliver.{key}"
            assert SECRET not in json.dumps([p.document() for p in plan.problems])


class TestWhereItSends:
    def test_a_redirect_is_not_followed(self, tmp_path: Path, receiver: Receiver) -> None:
        elsewhere = Receiver()
        receiver.answer = lambda n: (307, {"location": elsewhere.url}, b"")
        assert "HTTP 307" in _error(_surveyed(tmp_path, _hook(receiver)))
        assert len(receiver.requests) == 1 and elsewhere.requests == []
        elsewhere.server.shutdown()
        elsewhere.server.server_close()

    @pytest.mark.parametrize(
        "url",
        ["http://hooks.test/x", "http://127.0.0.1.hooks.test/x", "http://localhost.hooks.test/",
         "http://localhost\\@hooks.test/", "http://10.0.0.1/x", "http://0.0.0.0/x",
         "https://me:pw-SENTINEL@hooks.test/x", "ftp://localhost/x", "file:///etc/hosts",
         "hooks.test/x", "https://", "https://hooks.test:port/", "http://[::1", "",
         "https://hooks.test/SENTINEL\n", "https://hooks.test/\tSENTINEL", "\rhttps://hooks.test/",
         "https://hooks.test/SENTINEL\x7f", "https://hooks.test/SENTINEL\x00", " https://hooks.test/",
         "https://hooks.test/SENTINEL\u2028", "http://localhost\n/SENTINEL"],
    )  # fmt: skip
    def test_a_url_it_does_not_send_to_is_refused_by_the_plan_and_by_the_port(
        self, url: str
    ) -> None:
        plan = build_plan(_mission({"type": "webhook", "url": url}), load_plugins(), {})
        [problem] = plan.problems
        assert (problem.path, problem.kind) == ("subscriptions.0.deliver.url", "invalid_value")
        assert "https" in problem.fix and "SENTINEL" not in json.dumps(problem.document())
        with pytest.raises(CollectionError) as refused:
            post(url, b"{}", {}, timeout_s=1)
        assert refused.value.kind == "config" and "SENTINEL" not in str(refused.value)

    @pytest.mark.parametrize(
        "url",
        ["https://hooks.test/x?y=1", "http://localhost/x", "http://LOCALHOST:8080/", "http://[::1]:9/",
         "http://127.0.0.1:9/x"],
    )  # fmt: skip
    def test_one_sent_in_clear_is_this_machine_s_to_the_client_too(self, url: str) -> None:
        """What recon checks and what the client connects to are read by two parsers: for a URL
        recon lets through in clear, both read the same host."""
        assert post_refusal(url) is None
        read = httpx2.URL(url)
        assert read.scheme == "https" or read.host in LOOPBACK

    def test_what_is_sent_in_clear_goes_through_no_proxy(
        self, tmp_path: Path, receiver: Receiver, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        proxy = Receiver()
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
            monkeypatch.setenv(name, proxy.url)
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        document = _surveyed(tmp_path, _hook(receiver)).observation.deliver("m")
        assert document.deliveries[0].delivered == 1
        assert len(receiver.requests) == 1 and proxy.requests == []
        proxy.server.shutdown()
        proxy.server.server_close()

    @pytest.mark.parametrize(
        ("fault", "kind"),
        [
            (httpx2.InvalidURL("not a URL: {url}"), "config"),
            (ValueError("what of {url}?"), "transient"),
        ],
    )
    def test_no_error_quotes_more_of_the_url_than_its_origin(
        self, monkeypatch: pytest.MonkeyPatch, fault: Exception, kind: str
    ) -> None:
        """Regression: whatever the client raised was quoted, and it may quote the URL."""
        url = "https://hooks.test/T0KEN/hook?k=SENTINEL"
        raised = type(fault)(str(fault).format(url=url))

        def refuse(*args: Any, **kw: Any) -> Any:
            raise raised

        monkeypatch.setattr(httpx2.Client, "build_request", refuse)
        with pytest.raises(CollectionError) as failed:
            post(url, b"{}", {}, timeout_s=1)
        assert failed.value.kind == kind and "https://hooks.test" in failed.value.message
        assert "T0KEN" not in str(failed.value) and "SENTINEL" not in str(failed.value)

    def test_a_receiver_that_is_not_there_is_a_failed_attempt_naming_its_origin_alone(
        self, tmp_path: Path
    ) -> None:
        with socket.create_server(("127.0.0.1", 0)) as closed:
            port = closed.getsockname()[1]
        url = f"http://127.0.0.1:{port}/T0KEN/hook?k=SENTINEL"
        error = _error(_surveyed(tmp_path, {"type": "webhook", "url": url}))
        assert f"http://127.0.0.1:{port} did not answer: ConnectError" in error
        assert "T0KEN" not in error and "SENTINEL" not in error


@pytest.fixture
def slow() -> Iterator[Callable[[bytes, bytes], str]]:
    """Serves one reply: ``first`` at once, then ``then`` every 20 ms for as long as the
    connection is open."""
    servers: list[socket.socket] = []

    def serve(first: bytes, then: bytes) -> str:
        server = socket.create_server(("127.0.0.1", 0))
        servers.append(server)

        def reply() -> None:
            try:
                connection, _ = server.accept()
                with connection:
                    connection.recv(65536)
                    connection.sendall(first)
                    while True:
                        connection.sendall(then)
                        time.sleep(0.02)
            except OSError:
                pass

        threading.Thread(target=reply, daemon=True).start()
        return f"http://127.0.0.1:{server.getsockname()[1]}/"

    yield serve
    for server in servers:
        server.close()


class TestAReceiverIsBounded:
    @pytest.mark.parametrize(
        ("first", "then"),
        [(b"HTTP/1.1 200 OK\r\nX-Slow: ", b"a"),  # its headers never end
         (b"HTTP/1.1 500 No\r\nContent-Length: 9999\r\n\r\n", b"a"),  # its body crawls
         (b"", b"")],  # it says nothing
    )  # fmt: skip
    def test_one_that_answers_a_byte_at_a_time_is_let_go_at_the_timeout(
        self, tmp_path: Path, slow: Callable[[bytes, bytes], str], first: bytes, then: bytes
    ) -> None:
        hook = {"type": "webhook", "url": slow(first, then), "timeout": 0.5}
        recon = _surveyed(tmp_path, hook)
        started = time.monotonic()
        error = _error(recon)
        assert time.monotonic() - started < 1.5, "0.5 s, however the bytes come"
        assert "did not answer" in error
        until = time.monotonic() + 5
        while _posting() and time.monotonic() < until:
            time.sleep(0.05)
        assert not _posting(), "nothing of the attempt is left running"

    def test_no_more_of_a_reply_is_read_than_says_why(
        self, slow: Callable[[bytes, bytes], str]
    ) -> None:
        url = slow(b"HTTP/1.1 500 No\r\n\r\n", b"x" * 65536)
        started = time.monotonic()
        reply = post(url, b"{}", {}, timeout_s=5)
        assert time.monotonic() - started < 2
        assert reply.status == 500 and reply.said == "x" * 2048

    def test_a_2xx_is_delivered_whatever_its_body(
        self, slow: Callable[[bytes, bytes], str]
    ) -> None:
        url = slow(b"HTTP/1.1 200 OK\r\nContent-Length: 999999\r\n\r\n", b"x")
        assert post(url, b"{}", {}, timeout_s=2).status == 200


def _posting() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name == "recon-http"]
