"""Traffic department of builders_proxy: balancing, policy, journal.

The sub-departments a deployment edge needs around dispatch:
:class:`BackendPool` load balancing (round-robin / weighted /
least-connections / sticky / random, drain + health), owner-set
:class:`TrafficPolicy` (rate limit, IP lists, auth, CORS, header
and redirect rules), and the durable :class:`AccessJournal`
(append-only JSONL, rotation, recovery, aggregates).  Composed
into the one builders_proxy system: outcomes record into the
shared department-learning contract, health/QA/standalone proof
in ``nomorals.builders_proxy.department`` cover this package.
"""

from .balancing import (
    STRATEGIES,
    Backend,
    BackendPool,
    NoBackendAvailable,
)
from .journal import JOURNAL_SCHEMA, AccessJournal, aggregate_records
from .policy import (
    PolicyVerdict,
    RateLimiter,
    RedirectRule,
    TrafficPolicy,
    apply_header_rules,
    check_auth,
    cors_headers,
    ip_allowed,
)

__all__ = [
    "JOURNAL_SCHEMA",
    "STRATEGIES",
    "AccessJournal",
    "Backend",
    "BackendPool",
    "NoBackendAvailable",
    "PolicyVerdict",
    "RateLimiter",
    "RedirectRule",
    "TrafficPolicy",
    "aggregate_records",
    "apply_header_rules",
    "check_auth",
    "cors_headers",
    "ip_allowed",
]
