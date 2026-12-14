"""hardline's one registration with matrix: the schema of its own document, ``hardline.v1.call``,
at matrix's ``payload-type`` point, from hardline's ``matrix.extensions`` entry point. The name
is in hardline's namespace, so hardline registers it. Nothing of matrix is imported: the
registry is whatever matrix hands ``register``.
"""

from __future__ import annotations

from typing import Any

from hardline.domain.types import CALL_TYPE_URL, CallRecord


def register(registry: Any) -> None:
    registry.register_payload(CALL_TYPE_URL, CallRecord)
