"""matrix-hardline: hardline as a matrix model runtime.

matrix ships no model runtime that calls a model, and hardline knows nothing of matrix. This
distribution depends on both and holds the one adapter between them
(:mod:`matrix_hardline.runtime`), registered from its own ``matrix.extensions`` entry point:
install it, and ``type: matrix-hardline.v1.model-runtime`` under ``matrix.model_runtimes`` is
one model call through hardline, in any model family it has a registry row for.
"""

from .runtime import (
    FAILED_CALL_TYPE_URL,
    TYPE_URL,
    VERSION,
    FailedCall,
    HardlineModelRuntime,
    HardlineModelRuntimeConfig,
    reason,
    register,
)

__version__ = VERSION

__all__ = [
    "FAILED_CALL_TYPE_URL",
    "TYPE_URL",
    "FailedCall",
    "HardlineModelRuntime",
    "HardlineModelRuntimeConfig",
    "__version__",
    "reason",
    "register",
]
