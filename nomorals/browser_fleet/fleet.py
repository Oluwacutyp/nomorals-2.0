"""BrowserFleet facade — the department as one operable system.

Composes accounts, fingerprints, proxy pool, perception, planner,
scheduler, metrics, and learning behind one surface. Standalone: stdlib
only, no imports from the rest of Devon, provable end-to-end on the fake
driver (``run_self_proof``). The integrator wires it into commands /
departments later; wiring seams are documented in docs/BROWSER_FLEET.md.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import Future
from pathlib import Path

from .accounts import AccountRegistry, FleetAccount
from .drivers import BrowserDriver, FakeDriver, SessionContext
from .metrics import FleetMetrics, StrategyLearner
from .perception import VisionFallback
from .planner import PlanResult, Planner, Step, compile_intent
from .policy import AccountRegistration, DomainRateLimiter, PolicyError
from .proxy_pool import ProxyPool
from .scheduler import FleetScheduler, FleetSizing


class BrowserFleet:
    def __init__(self, driver: BrowserDriver | None = None, *,
                 profile: str = "standard",
                 state_dir: str | Path | None = None,
                 secret_resolver=None,
                 proxy_pool: ProxyPool | None = None,
                 rate_limit_s: float = 1.0,
                 vision_provider=None):
        self.driver = driver if driver is not None else FakeDriver()
        self.sizing = FleetSizing.for_profile(profile)
        self.registry = AccountRegistry(state_dir=state_dir)
        self.proxies = proxy_pool or ProxyPool()
        self.metrics = FleetMetrics()
        self.learner = StrategyLearner()
        self.rate_limiter = DomainRateLimiter(min_interval_s=rate_limit_s)
        self.planner = Planner(driver=self.driver,
                               secret_resolver=secret_resolver,
                               learner=self.learner,
                               rate_limiter=self.rate_limiter)
        self.scheduler = FleetScheduler(self.sizing)
        self.vision = VisionFallback(vision_provider)
        self._sessions: dict = {}          # account_id -> session_id
        self._lock = threading.Lock()

    # ------------------------------------------------------------- setup
    def add_account(self, account_id: str, *, kind: str = "own",
                    credential_refs: dict | None = None,
                    region: str | None = None) -> FleetAccount:
        """Register an account. Registration is the owner act — no
        attestation, terms acknowledgement, or kind whitelist gates it;
        ``kind`` is a free-form owner label."""
        account = FleetAccount(
            account_id=account_id,
            registration=AccountRegistration(
                account_id=account_id, kind=kind),
            credential_refs=dict(credential_refs or {}), region=region)
        self.registry.register(account)
        self.registry.restore(account_id)
        return account

    def _ensure_session(self, account: FleetAccount) -> str:
        with self._lock:
            sid = self._sessions.get(account.account_id)
            if sid is not None:
                return sid
            account.validate_launchable()
            proxy = self.proxies.assign(
                account.account_id,
                region=account.fingerprint.locale)
            ctx = SessionContext(account_id=account.account_id,
                                 fingerprint=account.fingerprint,
                                 proxy=proxy,
                                 cookies=account.cookies,
                                 storage_state=account.storage_state)
            sid = self.driver.open_session(ctx)
            self._sessions[account.account_id] = sid
            return sid

    def close_session(self, account_id: str) -> None:
        with self._lock:
            sid = self._sessions.pop(account_id, None)
        if sid is not None:
            account = self.registry.get(account_id)
            try:
                account.cookies = self.driver.cookies(sid)
            finally:
                self.driver.close_session(sid)
            self.registry.persist(account_id)

    # -------------------------------------------------------------- work
    def run_intent(self, account_id: str, intent, *,
                   lane: str = "background") -> Future:
        """Submit work. ``intent`` is NL text or a list of ``Step``.
        Returns a Future[PlanResult]; per-account ordering and cross-
        account parallelism are the scheduler's contract."""
        if isinstance(intent, str):
            steps = compile_intent(intent)
            label = intent[:60]
        else:
            steps = list(intent)
            label = "; ".join(s.describe() for s in steps)[:60]
        account = self.registry.get(account_id)
        account.validate_launchable()

        def _run(stop_event):
            started = time.monotonic()
            self.metrics.job_started()
            try:
                sid = self._ensure_session(account)
                result = self.planner.run(
                    sid, steps, stop_event=stop_event,
                    budget_steps=self.sizing.step_budget,
                    deadline=started + self.sizing.job_timeout_s,
                    on_step=lambda sr: self.metrics.step(
                        recovered=sr.attempts > 1))
            except PolicyError as exc:
                result = PlanResult(ok=False, label=exc.label)
            # Persist session state after every job (cookies may rotate).
            try:
                account.cookies = self.driver.cookies(
                    self._sessions[account_id])
                self.registry.persist(account_id)
            except Exception:
                pass
            self.metrics.job_finished(
                account_id, result.ok, result.label,
                duration_s=time.monotonic() - started,
                stopped=result.label == "stopped")
            return result

        return self.scheduler.submit(account_id, _run, lane=lane, label=label)

    def run_intent_sync(self, account_id: str, intent, *,
                        lane: str = "owner", timeout: float | None = None
                        ) -> PlanResult:
        return self.run_intent(account_id, intent, lane=lane).result(timeout)

    # ----------------------------------------------------- owner control
    def stop_account(self, account_id: str) -> int:
        return self.scheduler.stop_account(account_id)

    def stop_all(self) -> int:
        """Instant owner kill-switch across the fleet."""
        return self.scheduler.stop_all()

    def resume(self) -> None:
        self.scheduler.resume()

    def shutdown(self):
        for account_id in list(self._sessions):
            self.close_session(account_id)
        self.scheduler.shutdown()

    # ------------------------------------------------------------ health
    def health(self) -> dict:
        return {
            "driver": self.driver.name,
            "driver_unverified_live": self.driver.unverified_live,
            "vision_available": self.vision.available,
            "sizing": {"profile": self.sizing.profile,
                       "max_parallel": self.sizing.max_parallel,
                       "step_budget": self.sizing.step_budget,
                       "job_timeout_s": self.sizing.job_timeout_s},
            "accounts": len(self.registry),
            "open_sessions": len(self._sessions),
            "scheduler": self.scheduler.status(),
            "proxies": self.proxies.health(),
            "metrics": self.metrics.snapshot(),
            "learning": self.learner.report(),
        }


# ------------------------------------------------------------ self-proof

_DEMO_PAGES = {
    "https://example.test/login": """
        <html><title>Sign in</title><body data-set-cookie="session=abc123">
        <h1>Welcome back</h1>
        <form action="/dashboard">
          <label for="email">Email</label>
          <input id="email" type="email" name="email">
          <label for="pw">Password</label>
          <input id="pw" type="password" name="password">
          <button type="submit" data-nav="https://example.test/dashboard">Sign in</button>
        </form></body></html>""",
    "https://example.test/dashboard": """
        <html><title>Dashboard</title><body>
        <h1>Dashboard</h1><p>Welcome, owner</p>
        <span aria-label="Balance">NGN 12,500</span>
        <a href="https://example.test/login">Sign out</a>
        </body></html>""",
}


def run_self_proof() -> dict:
    """Standalone proof on the fake driver: parallel accounts, isolated
    sessions, secret-ref login, extraction, owner-directed task
    freedom (no moral intent screening), instant stop.
    No network, no real credentials."""
    checks = {}
    secrets = {"secret://fleet/demo-password": "demo-only-value"}
    fleet = BrowserFleet(driver=FakeDriver(_DEMO_PAGES), profile="standard",
                         secret_resolver=secrets.get, rate_limit_s=0.0)
    try:
        for acct in ("owner-main", "owner-test"):
            fleet.add_account(acct, kind="disposable_test",
                              credential_refs={"password":
                                               "secret://fleet/demo-password"})
        intent = ('go to https://example.test/login; '
                  'fill "Email" with owner@example.test; '
                  'fill "Password" with secret://fleet/demo-password; '
                  'click "Sign in"; check that "Welcome, owner" appears; '
                  'read "Balance"')
        futures = [fleet.run_intent(a, intent)
                   for a in ("owner-main", "owner-test")]
        results = [f.result(timeout=10) for f in futures]
        checks["parallel_login_ok"] = all(r.ok for r in results)
        checks["extracted_balance"] = all(
            r.extracted.get("Balance") == "NGN 12,500" for r in results)
        checks["sessions_isolated"] = len(fleet._sessions) == 2
        checks["cookies_per_account"] = all(
            fleet.registry.get(a).cookies.get("session") == "abc123"
            for a in ("owner-main", "owner-test"))
        fps = [fleet.registry.get(a).fingerprint
               for a in ("owner-main", "owner-test")]
        checks["fingerprints_distinct_and_coherent"] = (
            fps[0].seed != fps[1].seed
            and not fps[0].coherence_problems()
            and not fps[1].coherence_problems())
        # No moral gates: an owner-directed task is never refused for
        # its intent. (Grammar still labels what it cannot compile.)
        try:
            fleet.run_intent("owner-main", 'click "Sign in" and get fake likes')
            checks["no_moral_intent_refusal"] = False
        except PolicyError as exc:
            checks["no_moral_intent_refusal"] = (
                exc.label == "intent_not_understood")
        fleet.stop_all()
        stopped = fleet.run_intent("owner-main",
                                   "go to https://example.test/login")
        checks["instant_stop"] = stopped.result(timeout=5).label == "stopped"
        checks["metrics_recorded"] = \
            fleet.metrics.snapshot()["jobs_succeeded"] == 2
    finally:
        fleet.shutdown()
    return {"ok": all(checks.values()), "checks": checks,
            "driver": "fake", "live_browsing_proven": False}
