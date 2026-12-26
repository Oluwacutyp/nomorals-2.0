"""Browser fleet: parallel headless browsing on owner-registered accounts.

God-tier department, standalone: fleet scheduler (per-account lanes,
parallel across, owner lane + instant stop), consistent per-account
fingerprints, sticky health-tracked proxy pool, DOM/accessibility-tree
perception (no vision required), intent planner with perceive/act/verify
and recovery, isolated session persistence, profile-aware sizing,
metrics + failure learning with true labels, fake driver legs for tests
and a labelled-unverified real CDP/Playwright adapter seam.

No moral gates: no intent screening, no attestation/terms gate, no
account-kind whitelist — the owner directs, Devon runs. Kept guards
protect the owner only: credentials as secret references, per-domain
rate limits, tenant isolation, instant stop. See docs/BROWSER_FLEET.md
and docs/NO_MORAL_GATES_AUDIT.md.
"""
from .accounts import AccountRegistry, FleetAccount
from .drivers import BrowserDriver, DriverError, FakeDriver, PlaywrightCDPDriver, SessionContext
from .fingerprint import FingerprintProfile, fingerprint_for
from .fleet import BrowserFleet, run_self_proof
from .metrics import FleetMetrics, StrategyLearner
from .perception import Node, PageSnapshot, VisionFallback, perceive_ax_tree, perceive_html
from .planner import Planner, PlanResult, Step, StepResult, compile_intent
from .policy import (
                      AccountRegistration,
                      DomainRateLimiter,
                      FleetError,
                      PolicyError,
                      is_secret_ref,
                      redact,
)
from .proxy_pool import ProxyEndpoint, ProxyPool
from .scheduler import FleetScheduler, FleetSizing

__all__ = [
    "AccountRegistration", "AccountRegistry", "BrowserDriver", "BrowserFleet",
    "DomainRateLimiter", "DriverError", "FakeDriver", "FingerprintProfile",
    "FleetAccount", "FleetMetrics", "FleetScheduler", "FleetSizing", "Node",
    "PageSnapshot", "PlanResult", "Planner", "PlaywrightCDPDriver",
    "FleetError", "PolicyError", "ProxyEndpoint", "ProxyPool", "SessionContext", "Step",
    "StepResult", "StrategyLearner", "VisionFallback", "compile_intent",
    "fingerprint_for", "is_secret_ref", "perceive_ax_tree", "perceive_html",
    "redact", "run_self_proof",
]
