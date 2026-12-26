"""Identity documents — vault-reference expiry tracking."""

from .documents import DOC_TYPES, IdentityDocument, IdentityTracker, validate_number_ref
from .service import (
    EXPIRY_JOB,
    EXPIRY_TOOL,
    IdentityService,
    ensure_identity_expiry_job,
    identity_config,
    run_identity_expiry_tick_once,
)

__all__ = [
    "DOC_TYPES", "EXPIRY_JOB", "EXPIRY_TOOL", "IdentityDocument",
    "IdentityService", "IdentityTracker", "ensure_identity_expiry_job",
    "identity_config", "run_identity_expiry_tick_once",
    "validate_number_ref",
]

# -- wave-231 composed query (lazy: query.py reaches the service
# and department lazily, so importing the package stays cheap) --
_QUERY_NAMES = (
    "IDENTITY_QUERY_ACTIONS", "identity_is_write",
    "identity_query", "format_identity_query",
)
__all__ += list(_QUERY_NAMES)


def __getattr__(name: str):
    """Lazy query surface (PEP 562)."""
    if name in _QUERY_NAMES:
        from . import query as _query

        return getattr(_query, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
