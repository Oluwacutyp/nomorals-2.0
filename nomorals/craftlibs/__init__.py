"""Devon's shared libraries (Craft-Libs port).

The one home for the code the craft organs share: the
deterministic ZIP package codec (cad + layout), the two noise
engines (textures' f32-exact point engine + material's grid
engine), the ai-core data model, the shared PDF surface and the
i18n formatting rung. Each module is importable on its own; this
package only names them.
"""

from . import ai, attribution, codec, i18n, noise, parity, pdf

__all__ = ["ai", "attribution", "codec", "i18n", "noise", "parity",
           "pdf"]


# -- department corporation surface (lazy: importing the package
# must stay cheap; the lanes/learning organ loads on first use) --
_DEPARTMENT_NAMES = (
    "CAPABILITIES", "SPECIALISTS", "TOOL_SPEC",
    "CraftlibsPipeline", "ai_check", "capability_matrix",
    "codec_roundtrip", "craftlibs_sizing", "department_status",
    "doctor", "health", "i18n_check", "learning_stats",
    "metrics", "noise_sample", "parity_check", "pdf_check",
    "qa_self_check", "record_craftlibs_outcome",
    "run_craftlibs_department", "run_job", "run_many",
    "self_test", "specialist_registry", "speed_proof",
    "synthetic_jobs",
)
__all__ += list(_DEPARTMENT_NAMES)


def __getattr__(name: str):
    """Lazy department surface (PEP 562)."""
    if name in _DEPARTMENT_NAMES:
        from . import department as _department

        return getattr(_department, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
