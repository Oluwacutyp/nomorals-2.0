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
