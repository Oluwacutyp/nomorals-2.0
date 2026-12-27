"""Wave 56 builder C: browser fleet department.

All legs fake/in-memory: no real browsing, no network, no real
credentials. Live CDP/Playwright browsing is labelled unverified.
"""
import json
import os
import stat
import threading

import pytest

from nomorals.browser_fleet import (
    BrowserFleet,
    FakeDriver,
    FleetScheduler,
    FleetSizing,
    PlaywrightCDPDriver,
    PolicyError,
    ProxyEndpoint,
    ProxyPool,
    Step,
    StrategyLearner,
    compile_intent,
    fingerprint_for,
    perceive_ax_tree,
    perceive_html,
    redact,
    run_self_proof,
)
from nomorals.browser_fleet.drivers import DriverError, SessionContext
from nomorals.browser_fleet.policy import DomainRateLimiter

PAGES = {
    "https://shop.test/login": """
        <html><title>Sign in</title><body data-set-cookie="sid=xyz">
        <h1>Welcome back</h1>
        <form><label for="em">Email</label>
        <input id="em" type="email">
        <label for="pw">Password</label>
        <input id="pw" type="password">
        <button data-nav="https://shop.test/home">Sign in</button></form>
        </body></html>""",
    "https://shop.test/home": """
        <html><title>Home</title><body><h1>Home</h1>
        <p>Hello owner</p><span aria-label="Balance">NGN 500</span>
        <a href="https://shop.test/login">Sign out</a>
        <button disabled>Locked action</button>
        </body></html>""",
}


def make_fleet(**kw):
    kw.setdefault("rate_limit_s", 0.0)
    kw.setdefault("secret_resolver",
                  {"secret://fleet/pw": "s3cr3t-value"}.get)
    fleet = BrowserFleet(driver=FakeDriver(PAGES), **kw)
    return fleet


def add(fleet, acct="owner-main", **kw):
    return fleet.add_account(acct, **kw)


# ------------------------------------------- no moral gates (wave 57)

@pytest.mark.parametrize("text", [
    "get fake likes on my post",
    "boost followers for this account",
    "vote multiple times in the poll",
    "impersonate the support agent",
    "send spam to everyone",
    "credential stuffing against the login",
])
def test_owner_intent_never_morally_refused(text):
    """Regression (Stephanie, wave 57): no intent screening. The NL
    grammar may label a clause it cannot compile
    (intent_not_understood) — it may never refuse the owner's task
    for its purpose."""
    from nomorals.browser_fleet import compile_intent
    try:
        compile_intent(text)
    except PolicyError as exc:
        assert exc.label == "intent_not_understood", exc.label


def test_owner_directed_fleet_task_runs_on_fake_driver():
    """Owner-directed task with formerly-screened wording runs end to
    end on the fake driver; registration needs no attestation/terms
    and kind is a free-form label."""
    fleet = make_fleet()
    try:
        fleet.add_account("a1")                      # no attestation
        fleet.add_account("a2", kind="anything")     # no kind whitelist
        intent = ('go to https://shop.test/login; '
                  'fill "Email" with owner@shop.test; '
                  'fill "Password" with secret://fleet/pw; '
                  'click "Sign in"; check that "Hello owner" appears')
        for acct in ("a1", "a2"):
            res = fleet.run_intent_sync(acct, intent)
            assert res.ok, res.summary()
        # Structured steps likewise unscreened.
        res = fleet.run_intent_sync(
            "a1", [Step("goto", target="https://shop.test/login"),
                   Step("click", target="Sign in")])
        assert res.ok, res.summary()
    finally:
        fleet.shutdown()


def test_plaintext_credentials_refused_everywhere():
    fleet = make_fleet()
    try:
        with pytest.raises(PolicyError) as exc:
            fleet.add_account("a1",
                              credential_refs={"password": "hunter2"})
        assert exc.value.label == "plaintext_secret_refused"
    finally:
        fleet.shutdown()
    with pytest.raises(PolicyError):
        ProxyEndpoint("p1", "http://proxy.test:8080", credential_ref="hunter2")
    with pytest.raises(ValueError):
        ProxyEndpoint("p2", "http://user:pass@proxy.test:8080")


def test_redact_scrubs_secrets():
    assert "s3cr3t" not in redact("pw=s3cr3t-value ok", ["s3cr3t-value"])
    assert "hunter2" not in redact("password: hunter2")


def test_rate_limiter_spaces_same_domain():
    ticks = [0.0]
    limiter = DomainRateLimiter(min_interval_s=1.0,
                                _clock=lambda: ticks[0],
                                _sleep=lambda s: ticks.__setitem__(0, ticks[0] + s))
    assert limiter.wait_turn("https://a.test/x") == 0.0
    assert limiter.wait_turn("https://b.test/x") == 0.0   # other domain free
    waited = limiter.wait_turn("https://a.test/y")
    assert waited >= 1.0


# ----------------------------------------------------------- fingerprint

def test_fingerprint_consistent_per_account_distinct_across():
    a1, a2, b = fingerprint_for("acct-a"), fingerprint_for("acct-a"), \
        fingerprint_for("acct-b")
    assert a1 == a2                      # stable returning device
    assert a1.seed != b.seed
    assert a1.canvas_noise_seed != b.canvas_noise_seed
    assert not a1.coherence_problems() and not b.coherence_problems()
    assert a1.languages[0] == a1.locale


def test_fingerprint_region_pinning_coherent():
    fp = fingerprint_for("acct-ng", region="en-NG")
    assert fp.locale == "en-NG" and fp.timezone == "Africa/Lagos"
    overrides = fp.launch_overrides()
    assert overrides["timezone_id"] == "Africa/Lagos"
    assert overrides["user_agent"] == fp.user_agent
    with pytest.raises(ValueError):
        fingerprint_for("x", region="xx-XX")


# ----------------------------------------------------------------- proxy

def test_proxy_sticky_health_rotation():
    pool = ProxyPool(failure_threshold=2, cooldown_s=60)
    pool.add(ProxyEndpoint("p1", "http://one.test:8080",
                           credential_ref="secret://proxy/p1"))
    pool.add(ProxyEndpoint("p2", "http://two.test:8080"))
    first = pool.assign("acct-a")
    assert pool.assign("acct-a") is first          # sticky
    assert "secret://" not in repr(first)          # no cred material in repr
    pool.report(first.proxy_id, False)
    pool.report(first.proxy_id, False)             # threshold -> unhealthy
    second = pool.assign("acct-a")
    assert second is not first and second.healthy  # rotated + re-stuck
    assert pool.assign("acct-a") is second
    health = pool.health()
    assert health["total"] == 2 and health["available"] == 1


def test_proxy_empty_pool_means_direct():
    assert ProxyPool().assign("acct") is None


# ------------------------------------------------------------ perception

def test_perception_dom_roles_names_states():
    snap = perceive_html(PAGES["https://shop.test/login"],
                         url="https://shop.test/login")
    assert snap.title == "Sign in"
    email = snap.find_one(role="textbox", name="Email")
    pw = snap.find_one(role="textbox", name="Password")
    button = snap.find_one(role="button", name="Sign in")
    assert email and pw and button
    assert pw.states.get("password") is True
    assert pw.value == ""                          # never echo passwords
    assert snap.contains_text("Welcome back")
    assert "button 'Sign in'" in snap.outline()


def test_perception_ax_tree_no_vision_needed():
    ax = {"role": "WebArea", "name": "Home", "children": [
        {"role": "button", "name": "Pay now"},
        {"role": "textbox", "name": "Amount", "value": "500"},
        {"role": "checkbox", "name": "Remember me", "checked": True},
        {"role": "button", "name": "Locked", "disabled": True},
    ]}
    snap = perceive_ax_tree(ax, url="https://x.test/", title="Home")
    assert snap.find_one(role="button", name="Pay now").interactive
    assert snap.find_one(role="checkbox", name="Remember me").states["checked"]
    assert not snap.find_one(role="button", name="Locked").interactive
    assert snap.source == "ax"


# --------------------------------------------------------------- planner

def test_compile_intent_grammar_and_refusal():
    steps = compile_intent(
        'go to https://shop.test/login; fill "Email" with a@b.test; '
        'click "Sign in" button; check that "Hello" appears; read "Balance"')
    assert [s.kind for s in steps] == ["goto", "fill", "click",
                                       "assert_text", "extract"]
    assert steps[2].role == "button"
    with pytest.raises(PolicyError) as exc:
        compile_intent("do the thing with the stuff")
    assert exc.value.label == "intent_not_understood"


def test_planner_login_flow_secret_ref_and_verify():
    fleet = make_fleet()
    try:
        add(fleet)
        result = fleet.run_intent_sync(
            "owner-main",
            'go to https://shop.test/login; '
            'fill "Email" with owner@shop.test; '
            'fill "Password" with secret://fleet/pw; '
            'click "Sign in"; check that "Hello owner" appears; '
            'read "Balance"')
        assert result.ok, result.summary()
        assert result.extracted["Balance"] == "NGN 500"
        # Secret value typed into the page but never in logs/results.
        driver = fleet.driver
        sid = fleet._sessions["owner-main"]
        assert driver.filled(sid)["pw"] == "s3cr3t-value"
        assert "s3cr3t-value" not in repr(driver.action_log)
        assert "s3cr3t-value" not in result.summary()
        assert fleet.registry.get("owner-main").cookies["sid"] == "xyz"
    finally:
        fleet.shutdown()


def test_planner_password_plaintext_refused():
    fleet = make_fleet()
    try:
        add(fleet)
        result = fleet.run_intent_sync("owner-main", [
            Step("goto", target="https://shop.test/login"),
            Step("fill", target="Password", value="hunter2"),
        ])
        assert not result.ok
        assert result.label == "password_plaintext_refused"
    finally:
        fleet.shutdown()


def test_planner_missing_element_true_label_and_learning():
    fleet = make_fleet()
    try:
        add(fleet)
        result = fleet.run_intent_sync("owner-main", [
            Step("goto", target="https://shop.test/home"),
            Step("click", target="Nonexistent control"),
        ])
        assert not result.ok and result.label == "element_not_found"
        assert "visible controls" in result.steps[-1].detail
        assert fleet.metrics.snapshot()["failures_by_label"][
            "element_not_found"] == 1
        assert fleet.learner.events  # observed failure recorded
    finally:
        fleet.shutdown()


def test_planner_verify_text_gate():
    fleet = make_fleet()
    try:
        add(fleet)
        result = fleet.run_intent_sync("owner-main", [
            Step("goto", target="https://shop.test/login"),
            Step("click", target="Sign in", verify_text="Never appears"),
        ])
        assert not result.ok and result.label == "verification_failed"
    finally:
        fleet.shutdown()


def test_strategy_learner_demotes_failing_leg():
    learner = StrategyLearner()
    assert learner.order("h.test", "button")[0] == "role_name"
    for _ in range(3):
        learner.observe("h.test", "button", "role_name", False,
                        "element_not_found")
    learner.observe("h.test", "button", "text", True)
    assert learner.order("h.test", "button")[0] == "text"
    assert learner.order("other.test", "button")[0] == "role_name"


# ------------------------------------------------------------- scheduler

def test_scheduler_per_account_order_parallel_across():
    sched = FleetScheduler(FleetSizing.for_profile("standard"))
    order, lock = [], threading.Lock()
    barrier = threading.Barrier(2)

    def make(acct, n, sync=False):
        def run(stop):
            if sync:
                barrier.wait(timeout=5)   # proves cross-account parallelism
            with lock:
                order.append((acct, n))
            return n
        return run
    try:
        futures = [sched.submit("a", make("a", 1, sync=True)),
                   sched.submit("b", make("b", 1, sync=True)),
                   sched.submit("a", make("a", 2)),
                   sched.submit("a", make("a", 3))]
        assert [f.result(timeout=5) for f in futures] == [1, 1, 2, 3]
        a_order = [n for acct, n in order if acct == "a"]
        assert a_order == [1, 2, 3]       # lane FIFO preserved
    finally:
        sched.shutdown()


def test_scheduler_owner_lane_preempts_queued_background():
    sched = FleetScheduler(FleetSizing(profile="tiny", max_parallel=1,
                                       step_budget=10, job_timeout_s=60))
    gate = threading.Event()
    order = []
    try:
        first = sched.submit("a", lambda stop: gate.wait(5))
        bg = sched.submit("b", lambda stop: order.append("bg"))
        owner = sched.submit("c", lambda stop: order.append("owner"),
                             lane="owner")
        gate.set()
        first.result(timeout=5); bg.result(timeout=5); owner.result(timeout=5)
        assert order == ["owner", "bg"]
    finally:
        gate.set()
        sched.shutdown()


def test_scheduler_instant_stop():
    sched = FleetScheduler(FleetSizing.for_profile("small"))
    started = threading.Event()

    def long_job(stop):
        started.set()
        stop.wait(10)
        from nomorals.browser_fleet import PlanResult
        return PlanResult(ok=False, label="stopped" if stop.is_set() else "ran")
    try:
        running = sched.submit("a", long_job)
        assert started.wait(5)
        queued = sched.submit("a", lambda stop: "should not run")
        affected = sched.stop_all()
        assert affected == 2
        assert queued.result(timeout=5).label == "stopped"
        assert running.result(timeout=5).label == "stopped"
        after = sched.submit("b", lambda stop: "nope")
        assert after.result(timeout=5).label == "stopped"
        sched.resume()
        assert sched.submit("b", lambda stop: "yes").result(timeout=5) == "yes"
    finally:
        sched.shutdown()


def test_profile_sizing_capability_identical_numbers_adapt():
    tiny = FleetSizing.for_profile("tiny")
    server = FleetSizing.for_profile("server")
    assert tiny.max_parallel < server.max_parallel
    assert FleetSizing.for_profile("auto", cpu_count=1, memory_gb=2).profile == "tiny"
    assert FleetSizing.for_profile("auto", cpu_count=16, memory_gb=32).profile == "server"
    with pytest.raises(ValueError):
        FleetSizing.for_profile("enormous")


# ------------------------------------------------------------------ fleet

def test_fleet_parallel_accounts_isolated_sessions(tmp_path):
    fleet = make_fleet(state_dir=tmp_path)
    try:
        add(fleet, "owner-main")
        add(fleet, "owner-test", kind="disposable_test")
        intent = ('go to https://shop.test/login; '
                  'fill "Password" with secret://fleet/pw; '
                  'click "Sign in"; check that "Hello owner" appears')
        futures = [fleet.run_intent(a, intent)
                   for a in ("owner-main", "owner-test")]
        assert all(f.result(timeout=10).ok for f in futures)
        assert len(set(fleet._sessions.values())) == 2
        # Persisted per account, 0600, no plaintext credential inside.
        for acct in ("owner-main", "owner-test"):
            path = tmp_path / f"{acct}.session.json"
            assert path.exists()
            assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
            payload = json.loads(path.read_text())
            assert payload["account_id"] == acct
            assert "s3cr3t-value" not in path.read_text()
        health = fleet.health()
        assert health["accounts"] == 2
        assert health["metrics"]["jobs_succeeded"] == 2
        assert health["driver_unverified_live"] is False
        assert health["vision_available"] is False
    finally:
        fleet.shutdown()


def test_fleet_session_restore(tmp_path):
    fleet = make_fleet(state_dir=tmp_path)
    add(fleet)
    fleet.run_intent_sync("owner-main", "go to https://shop.test/login")
    fleet.shutdown()
    fleet2 = make_fleet(state_dir=tmp_path)
    try:
        account = add(fleet2)
        assert account.cookies.get("sid") == "xyz"   # restored, isolated jar
    finally:
        fleet2.shutdown()


def test_fleet_stop_account_only():
    fleet = make_fleet()
    try:
        add(fleet, "a")
        add(fleet, "b")
        fleet.stop_account("a")
        assert fleet.run_intent("a", "go to https://shop.test/login") \
            .result(timeout=5).label == "stopped"
        assert fleet.run_intent_sync("b", "go to https://shop.test/login").ok
    finally:
        fleet.shutdown()


def test_self_proof():
    report = run_self_proof()
    assert report["ok"], report
    assert report["live_browsing_proven"] is False


# ------------------------------------------------------- real adapter seam

class _FakeLocator:
    def __init__(self, page, role, name):
        self.page, self.role, self.name = page, role, name

    def click(self):
        self.page.clicked.append((self.role, self.name))
        self.page._url = "https://real.test/home"

    def fill(self, value):
        self.page.filled[(self.role, self.name)] = value


class _FakePage:
    """Playwright-shaped page object; adapter mapping proven, live not."""
    def __init__(self):
        self._url = "about:blank"
        self.clicked, self.filled = [], {}

        class _AX:
            def snapshot(inner):
                return {"role": "WebArea", "name": "Login", "children": [
                    {"role": "textbox", "name": "Email"},
                    {"role": "button", "name": "Sign in"}]}
        self.accessibility = _AX()

        class _Ctx:
            def cookies(inner):
                return [{"name": "sid", "value": "real-ish"}]
        self.context = _Ctx()

    @property
    def url(self):
        return self._url

    def goto(self, url):
        self._url = url

    def title(self):
        return "Login"

    def content(self):
        return "<html><title>Login</title></html>"

    def get_by_role(self, role, name=None):
        return _FakeLocator(self, role, name)

    def close(self):
        pass


def test_playwright_adapter_mapping_unverified_live():
    driver = PlaywrightCDPDriver(page_factory=lambda ctx: _FakePage())
    assert driver.unverified_live is True
    sid = driver.open_session(SessionContext(account_id="a"))
    snap = driver.goto(sid, "https://real.test/login")
    assert snap.source == "ax"
    node = snap.find_one(role="button", name="Sign in")
    driver.click(sid, node)
    assert driver.cookies(sid) == {"sid": "real-ish"}
    driver.close_session(sid)
    with pytest.raises(DriverError):
        driver.snapshot(sid)


def test_playwright_adapter_without_factory_labelled():
    driver = PlaywrightCDPDriver()
    with pytest.raises(DriverError) as exc:
        driver.open_session(SessionContext(account_id="a"))
    assert exc.value.label == "driver_unavailable"
