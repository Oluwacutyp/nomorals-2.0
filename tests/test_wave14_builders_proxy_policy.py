"""Wave-14 builders_proxy traffic: owner-set policy department."""

from __future__ import annotations

import base64

from nomorals.builders_proxy.traffic import policy
from nomorals.builders_proxy.traffic.policy import (
    RateLimiter,
    RedirectRule,
    TrafficPolicy,
    apply_header_rules,
    check_auth,
    cors_headers,
    ip_allowed,
)


def test_rate_limiter_bucket_refill_and_unlimited():
    limiter = RateLimiter(2.0, burst=2.0)
    assert limiter.allow("k", now=100.0)
    assert limiter.allow("k", now=100.0)
    assert not limiter.allow("k", now=100.0)
    assert limiter.retry_after_s("k", now=100.0) == 0.5
    assert limiter.allow("k", now=100.5)  # refilled
    assert limiter.allow("other", now=100.0)  # per-key isolation
    unlimited = RateLimiter(0)
    assert all(unlimited.allow("k") for _ in range(1000))
    assert unlimited.stats()["unlimited"]


def test_ip_lists_deny_wins():
    assert ip_allowed("192.0.2.1")
    assert not ip_allowed("10.1.2.3", deny=["10.0.0.0/8"])
    assert ip_allowed("192.0.2.1", allow=["192.0.2.0/24"],
                      deny=["10.0.0.0/8"])
    assert not ip_allowed("198.51.100.9", allow=["192.0.2.0/24"])
    assert not ip_allowed("not-an-ip", allow=["192.0.2.0/24"])


def test_auth_basic_bearer_and_open_default():
    assert check_auth({})
    token = base64.b64encode(b"owner:secret").decode()
    assert check_auth({"Authorization": f"Basic {token}"},
                      basic_users={"owner": "secret"})
    assert not check_auth({"Authorization": f"Basic {token}"},
                          basic_users={"owner": "wrong"})
    assert check_auth({"authorization": "Bearer abc"},
                      bearer_tokens=["abc"])
    assert not check_auth({"authorization": "Bearer nope"},
                          bearer_tokens=["abc"])
    assert not check_auth({}, bearer_tokens=["abc"])


def test_cors_and_header_rules():
    assert cors_headers("https://app.example",
                        allowed_origins=["https://app.example"])[
        "Access-Control-Allow-Origin"] == "https://app.example"
    assert cors_headers("https://evil.example",
                        allowed_origins=["https://app.example"]) == {}
    assert cors_headers("https://x.example",
                        allowed_origins=["*"])[
        "Access-Control-Allow-Origin"] == "*"
    out = apply_header_rules(
        {"X-Old": "1", "Keep": "2"},
        set_headers={"X-New": "3"}, remove_headers=["x-old"])
    assert out == {"Keep": "2", "X-New": "3"}


def test_policy_verdicts_redirect_and_owner_override():
    policy_obj = TrafficPolicy(
        redirects=(RedirectRule("/old", "https://example.com/new"),),
        bearer_tokens=("tok",))
    verdict = policy_obj.evaluate(path="/old/page")
    assert verdict.status == 308
    assert verdict.redirect_to == "https://example.com/new/page"
    assert policy_obj.evaluate(path="/app").status == 401
    assert policy_obj.evaluate(
        path="/app",
        headers={"Authorization": "Bearer tok"}).allowed
    assert TrafficPolicy(
        deny_ips=("0.0.0.0/0",), owner_override=True).evaluate(
            client_ip="10.0.0.1").allowed
    described = policy_obj.describe()
    assert described["bearer_tokens_configured"] == 1
    assert "'tok'" not in str(described)  # secrets never echoed
    assert policy.TrafficPolicy is TrafficPolicy
