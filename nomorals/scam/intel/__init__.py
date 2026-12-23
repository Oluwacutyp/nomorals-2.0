"""Intel department of scam: store, identity, campaign.

The corporation around scoring: :class:`VerdictStore` durable
verdict journal + owner feedback (precision/recall truth) +
allow/block lists with owner override, identity evidence
(homoglyph/typosquat domains, email-header authentication,
indicator extraction), and campaign analysis (parallel batch
assessment, shared-indicator clustering, auditable explain).
Outcomes record into department learning; health/QA/standalone
proof in ``nomorals.scam.department`` cover this package.
"""

from .campaign import (
    assess_batch,
    cluster_campaigns,
    enrich_assessment,
    explain,
)
from .identity import (
    BRAND_DOMAINS,
    assess_domain,
    assess_email_headers,
    edit_distance,
    extract_indicators,
    homoglyph_normalize,
)
from .store import STORE_SCHEMA, VerdictStore, text_hash

__all__ = [
    "BRAND_DOMAINS",
    "STORE_SCHEMA",
    "VerdictStore",
    "assess_batch",
    "assess_domain",
    "assess_email_headers",
    "cluster_campaigns",
    "edit_distance",
    "enrich_assessment",
    "explain",
    "extract_indicators",
    "homoglyph_normalize",
    "text_hash",
]
