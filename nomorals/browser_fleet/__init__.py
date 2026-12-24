"""Browser fleet: parallel headless browsing for the owner's own accounts.

God-tier department, standalone: fleet scheduler (per-account lanes,
parallel across, owner lane + instant stop), consistent per-account
fingerprints, sticky health-tracked proxy pool, DOM/accessibility-tree
perception (no vision required), intent planner with perceive/act/verify
and recovery, isolated session persistence, profile-aware sizing,
metrics + failure learning with true labels, fake driver legs for tests
and a labelled-unverified real CDP/Playwright adapter seam.

Legitimate owner use only, enforced in code: owner-attested own or
disposable test accounts, no fake engagement / impersonation / spam /
vote manipulation, site-terms acknowledgement, per-domain rate limits,
credentials as secret references only. See docs/BROWSER_FLEET.md.
"""
from .accounts import AccountRegistry, FleetAccount
from .drivers import (BrowserDriver, DriverError, FakeDriver,
                      PlaywrightCDPDriver, SessionContext)
from .fingerprint import FingerprintProfile, fingerprint_for
from .fleet import BrowserFleet, run_self_proof
from .metrics import FleetMetrics, StrategyLearner
from .perception import (Node, PageSnapshot, VisionFallback, perceive_ax_tree,
                         perceive_html)
from .planner import PlanResult, Planner, Step, StepResult, compile_intent
from .policy import (AccountAttestation, DomainRateLimiter, PolicyError,
                     is_secret_ref, redact, screen_intent)
from .proxy_pool import ProxyEndpoint, ProxyPool
from .scheduler import FleetScheduler, FleetSizing

__all__ = [
    "AccountAttestation", "AccountRegistry", "BrowserDriver", "BrowserFleet",
    "DomainRateLimiter", "DriverError", "FakeDriver", "FingerprintProfile",
    "FleetAccount", "FleetMetrics", "FleetScheduler", "FleetSizing", "Node",
    "PageSnapshot", "PlanResult", "Planner", "PlaywrightCDPDriver",
    "PolicyError", "ProxyEndpoint", "ProxyPool", "SessionContext", "Step",
    "StepResult", "StrategyLearner", "VisionFallback", "compile_intent",
    "fingerprint_for", "is_secret_ref", "perceive_ax_tree", "perceive_html",
    "redact", "run_self_proof", "screen_intent",
]
