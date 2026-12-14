"""gnx's contracts with its siblings: the agreed exit codes and the agreed error envelope
(``components/capabilities/exit-codes.json`` and ``error-envelope.json``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, get_args

import pytest

import gnx
from gnx.domain.errors import ErrorKind

CONTRACTS = Path(__file__).resolve().parents[2]


def _contract(name: str) -> dict[str, Any]:
    path = CONTRACTS / name
    if not path.is_file():
        pytest.skip(f"not run from the repository: no {path}")
    loaded: dict[str, Any] = json.loads(path.read_text())
    return loaded


def test_the_agreed_kinds_keep_their_agreed_codes() -> None:
    agreed = _contract("exit-codes.json")["kinds"]
    shared = set(agreed) & set(gnx.EXIT_CODES)
    assert {k: gnx.EXIT_CODES[k] for k in shared} == {k: agreed[k] for k in shared}
    own = {k: code for k, code in gnx.EXIT_CODES.items() if k not in agreed}
    assert all(10 <= code < 128 for code in own.values()), own
    assert len(set(gnx.EXIT_CODES.values())) == len(gnx.EXIT_CODES)
    assert set(gnx.EXIT_CODES) - {"ok"} == set(get_args(ErrorKind))
    assert set(gnx.EXIT_CODES) == set(gnx.EXIT_MEANINGS) == set(gnx.EXIT_NEXT)


def test_the_envelope_is_the_agreed_shape() -> None:
    contract = _contract("error-envelope.json")
    assert "gnx" in contract["description"], "the contract names the tools it binds"
    error = gnx.refusal("twin", ("probe-one", "probe-two"))
    document = error.document()
    assert error.exit_code == 7 and list(document) == list(contract["envelope"])
    assert document["schema"] == "gnx.v1.error"
    assert list(document["error"]) == list(contract["envelope"]["error"])
    assert set(document["error"]["problems"][0]) == set(contract["problem"])
    assert document["error"]["problems"][0]["kind"] in contract["problem_kinds"]
