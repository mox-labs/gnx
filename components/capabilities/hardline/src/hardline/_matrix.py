"""hardline's one registration: the schema of its own document, ``hardline.v1.call``, at matrix's
``payload-type`` point, from hardline's ``gnx.extensions`` entry point. The name is in hardline's
namespace, so hardline registers it. Nothing of matrix is imported: only a session that reads
the point loads this.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hardline.domain.types import CALL_TYPE_URL, CallRecord

if TYPE_CHECKING:
    from gnx.registry import Registry


def register(registry: Registry) -> None:
    registry.register("payload-type", CALL_TYPE_URL, CallRecord)
