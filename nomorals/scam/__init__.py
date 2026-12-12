"""General scam signals — descriptor-driven scoring over any text.

Standalone surfaces: brain tool ``scam_assess``, chat ``/scam``,
CLI ``nm scam`` (see :mod:`nomorals.scam.surface` for the chat
rendering; composition with property/group_scamlink is injected
by the higher layers).
"""

from .signals import (
    SIGNAL_DESCRIPTORS,
    STRUCTURAL_CHECKS,
    assess,
    assess_listing,
    assess_url,
    caps,
    extract_urls,
    merge_link_verdict,
    status,
)
from .surface import control_scam, scam_buttons

__all__ = [
    "SIGNAL_DESCRIPTORS", "STRUCTURAL_CHECKS", "assess",
    "assess_listing", "assess_url", "caps", "control_scam",
    "extract_urls", "merge_link_verdict", "scam_buttons", "status",
]
