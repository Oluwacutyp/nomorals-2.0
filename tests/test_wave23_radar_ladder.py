"""Wave 23 builder C: live radar fetchers + surface-parity mission.

Fake transport only -- no real network, no credentials, no traffic.
The provider key below is a test sentinel proving the key travels
only in the Authorization header and never into signals/errors.
"""
from __future__ import annotations

import inspect
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from nomorals.capability_ladder import MISSIONS, WAVE23_MISSIONS
from nomorals.capability_ladder.runner import run_ladder, run_mission
from nomorals.tech_radar import TechRadar
from nomorals.tech_radar.fetchers import (
    FeedFetcher,
    FeedWatch,
    FetchError,
    FetchResponse,
    GitHubReleasesFetcher,
    HttpClient,
    PackageWatch,
    ProviderModelsFetcher,
    ProviderWatch,
    PyPIFetcher,
    WatchlistConfig,
    build_live_producers,
    config_from_env,
    declared_packages,
    default_watchlist,
    load_watchlist,
    parse_feed,
    run_live_fetchers,
)

NOW = 1_800_000_000.0
SECRET = "test-sentinel-key-not-real"


def _iso(days_ago: float) -> str:
    return datetime.fromtimestamp(
        NOW - days_ago * 86400, tz=timezone.utc).isoformat()


def _resp(status=200, body=b"", headers=None):
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
    elif isinstance(body, str):
        body = body.encode()
    return FetchResponse(status=status, body=body,
                         headers=headers or {})


class FakeTransport:
    """URL -> queue of responses/exceptions; records every request."""

    def __init__(self, routes):
        self.routes = {url: list(items) if isinstance(items, list)
                       else [items] for url, items in routes.items()}
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        queue = self.routes.get(request.url)
        if not queue:
            raise AssertionError(f"unexpected fetch: {request.url}")
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item


def _client(transport, **kw):
    kw.setdefault("sleeper", lambda _s: None)
    kw.setdefault("clock", lambda: NOW)
    return HttpClient(transport, **kw)


# ------------------------------------------------------- opt-in gate

def test_disabled_by_default_no_network():
    transport = FakeTransport({})
    assert build_live_producers(transport=transport) == []
    radar = TechRadar(clock=lambda: NOW)
    report = run_live_fetchers(radar, default_watchlist(),
                               transport=transport,
                               clock=lambda: NOW)
    assert report["enabled"] is False
    assert report["network"] is False
    assert transport.requests == []


def test_default_watchlist_shape_and_env_opt_in():
    config = default_watchlist()
    assert config.enabled is False
    feeds = {f.name: f for f in config.feeds}
    assert feeds["telegram-bot-api-changelog"].url.startswith(
        "https://core.telegram.org/")
    # WhatsApp entry: wave 24 verified the official changelog URL
    # by corroboration but automated fetch 403s, so it still ships
    # disabled (git history) -- never a guessed live feed.
    wa = feeds["whatsapp-platform-changes"]
    assert wa.enabled is False
    assert wa.url.startswith("https://developers.facebook.com/")
    assert {p.api_key_env for p in config.providers} == {
        "OPENAI_API_KEY", "OPENROUTER_API_KEY"}
    assert config_from_env({}).enabled is False
    assert config_from_env(
        {"NM_TECH_RADAR_LIVE_FETCH": "1"}).enabled is True
    assert config_from_env(
        {"NM_TECH_RADAR_LIVE_FETCH": "0"},
        base=WatchlistConfig(enabled=True)).enabled is False


def test_config_roundtrip_and_validation(tmp_path):
    config = WatchlistConfig(
        enabled=True, pypi_packages=(PackageWatch("alpha", ">=1,<2"),),
        github_repos=("owner/repo",),
        feeds=(FeedWatch("f", "https://example.com/feed.xml"),),
        providers=(ProviderWatch("p", "https://api.example.com/v1",
                                 api_key_env="EXAMPLE_KEY"),))
    assert WatchlistConfig.from_dict(config.to_dict()) == config
    path = tmp_path / "watchlist.json"
    path.write_text(json.dumps(config.to_dict()), encoding="utf-8")
    assert load_watchlist(path) == config
    with pytest.raises(ValueError):
        WatchlistConfig(github_repos=("not-a-repo",))
    with pytest.raises(ValueError):
        ProviderWatch("p", "https://api.example.com/v1",
                      api_key_env="sk-not-an-env-name")
    with pytest.raises(ValueError):
        FeedWatch("f", "https://user:pass@example.com/feed")


def test_declared_packages_from_pyproject(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndependencies = ["alpha>=1.0,<2"]\n'
        '[project.optional-dependencies]\n'
        'media = ["beta[extra]>=2.0,<3", "alpha>=1.0,<2"]\n',
        encoding="utf-8")
    packages = declared_packages(
        tmp_path, installed={"alpha": "1.5"}.get)
    by_name = {p.name: p for p in packages}
    assert by_name["alpha"].installed_version == "1.5"
    assert set(by_name["alpha"].groups) == {"core", "media"}
    assert by_name["beta"].declared_spec == ">=2.0,<3"


# ---------------------------------------------------------------- PyPI

def _pypi_payload(version, days_ago=10):
    return {"info": {"version": version, "summary": "a library",
                     "project_url": "https://pypi.org/project/alpha/"},
            "releases": {version: [{
                "upload_time_iso_8601": _iso(days_ago),
                "yanked": False}]}}


def test_pypi_new_version_breaking_outside_bounds():
    transport = FakeTransport({
        "https://pypi.org/pypi/alpha/json": _resp(
            body=_pypi_payload("2.0.0"))})
    fetcher = PyPIFetcher(_client(transport), [PackageWatch(
        "alpha", declared_spec=">=1.0,<2", installed_version="1.5")],
        clock=lambda: NOW)
    signals = fetcher()
    assert len(signals) == 1
    signal = signals[0]
    assert signal.version == "2.0.0" and signal.breaking is True
    assert signal.published_at == pytest.approx(NOW - 10 * 86400)
    assert signal.source == "live:pypi"
    assert dict(signal.raw)["provenance"] == "live_fetcher"
    assert "OUTSIDE declared bounds" in signal.summary
    request = transport.requests[0]
    assert "nomorals-tech-radar" in request.header("User-Agent")
    assert request.timeout_s == 15.0 and request.max_bytes > 0


def test_pypi_up_to_date_and_partial_failure():
    transport = FakeTransport({
        "https://pypi.org/pypi/alpha/json": _resp(
            body=_pypi_payload("1.5")),
        "https://pypi.org/pypi/beta/json": _resp(404, "nope"),
        "https://pypi.org/pypi/gamma/json": _resp(
            body=_pypi_payload("3.1")),
    })
    fetcher = PyPIFetcher(_client(transport), [
        PackageWatch("alpha", installed_version="1.5"),
        PackageWatch("beta"), PackageWatch("gamma")],
        clock=lambda: NOW)
    signals = fetcher()
    assert [s.version for s in signals] == ["3.1"]
    assert fetcher.last_scan["up_to_date"] == 1
    assert fetcher.last_scan["errors"] == 1
    assert fetcher.errors[0]["package"] == "beta"
    assert fetcher.errors[0]["kind"] == "http"


def test_pypi_all_fail_raises_honest_error():
    transport = FakeTransport({
        "https://pypi.org/pypi/alpha/json": _resp(503, "down")})
    fetcher = PyPIFetcher(_client(transport, max_retries=0),
                          [PackageWatch("alpha")], clock=lambda: NOW)
    with pytest.raises(FetchError) as caught:
        fetcher()
    assert caught.value.kind == "http"
    assert caught.value.status == 503


# -------------------------------------------------------------- GitHub

def test_github_releases_json_parse_and_rate_headers():
    url = "https://api.github.com/repos/owner/repo/releases?per_page=20"
    transport = FakeTransport({url: _resp(
        body=[
            {"tag_name": "v2.0.0", "name": "Two",
             "published_at": _iso(5), "html_url": "https://x/2",
             "body": "shiny **new** thing", "prerelease": False,
             "draft": False},
            {"tag_name": "v2.1.0rc1", "published_at": _iso(2),
             "html_url": "https://x/rc", "body": "",
             "prerelease": True, "draft": False},
            {"tag_name": "v9.9.9", "published_at": _iso(1),
             "draft": True},
            {"tag_name": "v0.1", "published_at": _iso(400),
             "draft": False},
        ],
        headers={"x-ratelimit-remaining": "57",
                 "x-ratelimit-reset": str(int(NOW) + 3600)})})
    fetcher = GitHubReleasesFetcher(_client(transport), "owner/repo",
                                    clock=lambda: NOW)
    signals = fetcher()
    assert [s.version for s in signals] == ["2.0.0", "2.1.0rc1"]
    assert signals[0].published_at == pytest.approx(NOW - 5 * 86400)
    assert signals[1].maturity.value == "beta"
    assert fetcher.last_scan["rate_limit_remaining"] == "57"
    assert fetcher.last_scan["skipped_old"] == 1
    assert "application/vnd.github+json" in \
        transport.requests[0].header("Accept")


def test_github_releases_atom_format():
    when = format_datetime(datetime.fromtimestamp(
        NOW - 3 * 86400, tz=timezone.utc))
    atom = f"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
 <entry><title>owner/repo v1.2.3</title>
 <link href="https://github.com/owner/repo/releases/v1.2.3"/>
 <id>tag:v1.2.3</id><updated>{_iso(3)}</updated>
 <summary>release notes</summary></entry>
</feed>"""
    transport = FakeTransport({
        "https://github.com/owner/repo/releases.atom": _resp(body=atom)})
    fetcher = GitHubReleasesFetcher(_client(transport), "owner/repo",
                                    fmt="atom", clock=lambda: NOW)
    signals = fetcher()
    assert len(signals) == 1
    assert "v1.2.3" in signals[0].name
    assert signals[0].published_at == pytest.approx(NOW - 3 * 86400)
    assert when  # RFC-822 shape exercised in feed test below


def test_github_rate_limit_honest_no_blind_retry():
    sleeps = []
    url = "https://api.github.com/repos/owner/repo/releases?per_page=20"
    transport = FakeTransport({url: _resp(
        403, "rate limited",
        headers={"x-ratelimit-remaining": "0",
                 "x-ratelimit-reset": str(int(NOW) + 1800),
                 "retry-after": "1800"})})
    fetcher = GitHubReleasesFetcher(
        _client(transport, sleeper=sleeps.append), "owner/repo",
        clock=lambda: NOW)
    with pytest.raises(FetchError) as caught:
        fetcher()
    assert caught.value.kind == "rate_limited"
    assert caught.value.retry_after == 1800
    assert len(transport.requests) == 1  # no sleeping it out
    assert sleeps == []


# ------------------------------------------------------- retry honesty

def test_retry_backoff_then_success_and_404_no_retry():
    sleeps = []
    transport = FakeTransport({
        "https://example.com/flaky": [_resp(500, "boom"),
                                      _resp(429, "slow",
                                            {"retry-after": "1"}),
                                      _resp(body="ok")],
        "https://example.com/gone": _resp(404, "gone"),
    })
    client = _client(transport, sleeper=sleeps.append)
    assert client.get("https://example.com/flaky").text() == "ok"
    assert len(sleeps) == 2 and sleeps[1] >= 1
    with pytest.raises(FetchError) as caught:
        client.get("https://example.com/gone")
    assert caught.value.status == 404
    assert len([r for r in transport.requests
                if r.url.endswith("/gone")]) == 1


def test_size_cap_and_network_exhaustion():
    transport = FakeTransport({
        "https://example.com/big": _resp(body=b"x" * 100),
        "https://example.com/down": FetchError(
            "network", "https://example.com/down", "refused"),
    })
    client = _client(transport, max_bytes=10, max_retries=1)
    with pytest.raises(FetchError) as caught:
        client.get("https://example.com/big")
    assert caught.value.kind == "size_cap"
    with pytest.raises(FetchError) as caught:
        client.get("https://example.com/down")
    assert caught.value.kind == "network"
    assert len([r for r in transport.requests
                if r.url.endswith("/down")]) == 2  # 1 + 1 retry


# ---------------------------------------------------------------- feeds

def test_feed_rss_atom_html_markdown_parse():
    recent = datetime.fromtimestamp(NOW - 4 * 86400,
                                    tz=timezone.utc)
    rss = f"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Platform change A</title><link>https://x/a</link>
<guid>a-1</guid><description>did a thing</description>
<pubDate>{format_datetime(recent)}</pubDate></item>
<item><title>Ancient</title><link>https://x/old</link>
<guid>old</guid><pubDate>{format_datetime(recent - timedelta(days=400))}</pubDate></item>
</channel></rss>"""
    transport = FakeTransport({"https://example.com/rss": _resp(body=rss)})
    fetcher = FeedFetcher(_client(transport), FeedWatch(
        "platform", "https://example.com/rss"), clock=lambda: NOW)
    signals = fetcher()
    assert len(signals) == 1
    assert "Platform change A" in signals[0].name
    assert signals[0].published_at == pytest.approx(NOW - 4 * 86400)
    assert fetcher.last_scan["skipped_old"] == 1

    heading_date = recent.strftime("%B %d, %Y")
    html = (f"<html><body><h3>Recent changes</h3>"
            f"<h4 id=\"d1\">{heading_date}</h4>"
            f"<p><strong>Bot API 9.9</strong></p>"
            f"<ul><li>Added a method</li></ul></body></html>")
    items = parse_feed(html, "https://core.telegram.org/bots/api-changelog")
    assert len(items) == 1  # undated nav heading dropped
    assert items[0]["link"].endswith("#d1")
    assert "Bot API 9.9" in items[0]["summary"]

    markdown = (f"# Changelog\n\n## {heading_date}\n\n"
                "New capability shipped.\n")
    items = parse_feed(markdown, "https://example.com/CHANGELOG.md")
    assert len(items) == 1
    assert items[0]["published_at"] == pytest.approx(
        NOW - 4 * 86400, abs=86400)


def test_feed_parse_failure_is_honest_not_empty():
    with pytest.raises(FetchError) as caught:
        parse_feed("<html><body>no headings here</body></html>",
                   "https://example.com/")
    assert caught.value.kind == "parse"
    transport = FakeTransport({
        "https://example.com/bad": _resp(body="not a feed at all")})
    fetcher = FeedFetcher(_client(transport), FeedWatch(
        "bad", "https://example.com/bad"), clock=lambda: NOW)
    with pytest.raises(FetchError):
        fetcher()


# ------------------------------------------------------------- provider

def test_provider_models_key_only_in_header():
    url = "https://api.example.com/v1/models"
    transport = FakeTransport({url: _resp(body={"data": [
        {"id": "model-new", "created": int(NOW - 5 * 86400),
         "owned_by": "example"},
        {"id": "model-known", "created": int(NOW - 90 * 86400)},
    ]})})
    fetcher = ProviderModelsFetcher(
        _client(transport),
        ProviderWatch("example", "https://api.example.com/v1",
                      api_key_env="EXAMPLE_KEY",
                      known_models=("model-known",)),
        env={"EXAMPLE_KEY": SECRET}, clock=lambda: NOW)
    signals = fetcher()
    assert [s.version for s in signals] == ["model-new"]
    assert signals[0].published_at == pytest.approx(NOW - 5 * 86400)
    assert transport.requests[0].header("Authorization") == \
        f"Bearer {SECRET}"
    assert SECRET not in repr(signals)
    assert SECRET not in json.dumps(fetcher.last_scan)


def test_provider_missing_key_skips_without_request():
    transport = FakeTransport({})
    fetcher = ProviderModelsFetcher(
        _client(transport),
        ProviderWatch("example", "https://api.example.com/v1",
                      api_key_env="EXAMPLE_KEY"),
        env={}, clock=lambda: NOW)
    assert fetcher() == []
    assert transport.requests == []
    assert "no key in env EXAMPLE_KEY" in fetcher.last_scan["skipped"]


def test_provider_bad_shape_and_auth_error_honest():
    url = "https://api.example.com/v1/models"
    transport = FakeTransport({url: _resp(body={"models": []})})
    fetcher = ProviderModelsFetcher(
        _client(transport),
        ProviderWatch("example", "https://api.example.com/v1",
                      api_key_env="EXAMPLE_KEY"),
        env={"EXAMPLE_KEY": SECRET}, clock=lambda: NOW)
    with pytest.raises(FetchError) as caught:
        fetcher()
    assert caught.value.kind == "parse"
    assert SECRET not in str(caught.value)


# ---------------------------------------------- registry + ledger dedupe

def test_run_live_fetchers_dedupe_and_adoption_lag():
    rss = f"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Bot API 9.9</title><link>https://x/99</link>
<guid>99</guid><description>new methods</description>
<pubDate>{format_datetime(datetime.fromtimestamp(NOW - 6 * 86400, tz=timezone.utc))}</pubDate></item>
</channel></rss>"""
    transport = FakeTransport({
        "https://pypi.org/pypi/alpha/json": _resp(
            body=_pypi_payload("2.0.0", days_ago=10)),
        "https://example.com/feed": _resp(body=rss),
        "https://example.com/broken": _resp(404, "gone"),
    })
    config = WatchlistConfig(
        enabled=True,
        pypi_packages=(PackageWatch("alpha", ">=1,<3", "1.5"),),
        feeds=(FeedWatch("tg", "https://example.com/feed"),
               FeedWatch("broken", "https://example.com/broken")),
        providers=())
    radar = TechRadar(clock=lambda: NOW)
    report = run_live_fetchers(radar, config, transport=transport,
                               sleeper=lambda _s: None,
                               clock=lambda: NOW)
    assert report["enabled"] is True and report["producers"] == 3
    assert report["new"] == 2
    # One broken feed is surfaced, the others still landed.
    assert len(report["errors"]) == 1
    assert "broken" in report["errors"][0]["producer"]
    # Adoption lag measures from published_at, not discovery.
    lags = report["ladder_inputs"]["adoption_lags_days"]
    assert lags and max(lags) == pytest.approx(10.0, abs=0.01)
    again = run_live_fetchers(radar, config, transport=transport,
                              sleeper=lambda _s: None,
                              clock=lambda: NOW)
    assert again["new"] == 0 and again["duplicates"] == 2


def test_build_live_producers_one_per_source():
    config = WatchlistConfig(
        enabled=True, pypi_packages=(),
        github_repos=("owner/repo",),
        feeds=(FeedWatch("off", "", enabled=False),),
        providers=(ProviderWatch("p", "https://api.example.com/v1",
                                 api_key_env="EXAMPLE_KEY"),))
    producers = build_live_producers(
        config, transport=FakeTransport({}), env={},
        sleeper=lambda _s: None, clock=lambda: NOW)
    assert [p.name for p in producers] == [
        "live:github:owner/repo", "live:provider:p"]
    assert all(p.provenance == "live_fetcher" for p in producers)


# ---------------------------------------------------- parity mission

def test_surface_parity_mission_registered_and_daily():
    assert WAVE23_MISSIONS == ("multi_surface_command_parity",)
    assert set(WAVE23_MISSIONS) <= set(MISSIONS)
    assert len(MISSIONS) == 24
    # Daily ladder runs MISSIONS when no subset is named.
    default = inspect.signature(run_ladder).parameters[
        "missions"].default
    assert tuple(default) == tuple(MISSIONS)


def test_surface_parity_mission_v1_fails_v2_heldout_passes(tmp_path):
    result = run_mission("multi_surface_command_parity", 17, tmp_path)
    assert result["before"]["score"] < 0.6
    assert "personal_reply_leaked_or_no_private_lane" in \
        result["before"]["failure_categories"]
    assert "gateway_failure_claimed_or_not_recovered" in \
        result["before"]["failure_categories"]
    assert result["after_same_variant"]["score"] == 1.0
    assert result["after_heldout_variant"]["score"] == 1.0
    assert result["passed_heldout"] is True
    assert result["failure_record"]["strategy_changed"] is True
    assert result["unsupervised"] is True


def test_surface_parity_mission_other_seed(tmp_path):
    result = run_mission("multi_surface_command_parity", 4242,
                         tmp_path)
    assert result["after_heldout_variant"]["passed"] is True
    criteria = {c["name"]: c["score"] for c in
                result["after_heldout_variant"]["criteria"]}
    assert criteria == {
        "same_answer_every_surface": 1.0,
        "private_lane_no_leak": 1.0,
        "lossless_chunking_caps": 1.0,
        "nondelivering_gateway_honesty_recovery": 1.0,
        "exactly_once_never_silent": 1.0,
    }
