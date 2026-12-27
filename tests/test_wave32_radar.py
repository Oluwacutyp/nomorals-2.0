"""Wave 32 builder E: WABetaInfo / WhatsApp Help verification.

Evidence (git history): the WABetaInfo RSS feed
(https://wabetainfo.com/feed) and a current article were opened
live 2026-12-23 -- current items with title/link/pubDate/guid, and
a structured Key Points table (Feature/Status/Compatibility/
Availability) in the article body.  The WhatsApp Help Center root
returned HTTP 403 to automated fetch and no feed shape was
verified, so it stays disabled.  Fixtures below are shaped like
those observations; fake transport only, no real network.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from email.utils import format_datetime

import pytest

from nomorals.tech_radar import parse_whatsapp_beta_feature as exported_parser
from nomorals.tech_radar.fetchers import (
    FeedFetcher,
    FeedWatch,
    FetchResponse,
    HttpClient,
    WatchlistConfig,
    build_live_producers,
    default_watchlist,
    parse_feed,
    parse_whatsapp_beta_feature,
)
from nomorals.tech_radar.models import Maturity

NOW = 1_800_000_000.0  # 2027-01-15 UTC


def _resp(body, status=200):
    if isinstance(body, str):
        body = body.encode()
    return FetchResponse(status=status, body=body, headers={})


class FakeTransport:
    def __init__(self, routes):
        self.routes = {url: list(items) if isinstance(items, list)
                       else [items] for url, items in routes.items()}
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        queue = self.routes.get(request.url)
        if not queue:
            raise AssertionError(f"unexpected fetch: {request.url}")
        return queue.pop(0) if len(queue) > 1 else queue[0]


def _client(transport):
    return HttpClient(transport, sleeper=lambda _s: None,
                      clock=lambda: NOW)


def _feed(name):
    return {f.name: f for f in default_watchlist().feeds}[name]


def _rss(items):
    """items: (title, link, guid, days_ago, description, content)"""
    body = ['<?xml version="1.0" encoding="UTF-8"?>'
            '<rss version="2.0" '
            'xmlns:content="http://purl.org/rss/1.0/modules/content/">'
            '<channel><title>WABetaInfo</title>']
    for title, link, guid, days_ago, desc, content in items:
        stamp = datetime.fromtimestamp(NOW - days_ago * 86400,
                                       tz=timezone.utc)
        body.append(
            f"<item><title>{title}</title><link>{link}</link>"
            f"<guid>{guid}</guid><description>{desc}</description>"
            f"<content:encoded><![CDATA[{content}]]></content:encoded>"
            f"<pubDate>{format_datetime(stamp)}</pubDate></item>")
    body.append("</channel></rss>")
    return "".join(body)


# Shaped like the verified 2026-12-23 article's Key Points table.
_SCHEDULED_CONTENT = (
    "<p>WhatsApp is bringing a new shortcut to the redesigned "
    "chat bar to quickly schedule messages.</p><table>"
    "<tr><td>Feature:</td><td>Scheduled messages shortcut</td></tr>"
    "<tr><td>Status:</td><td>Rolling out</td></tr>"
    "<tr><td>Compatibility:</td><td>WhatsApp beta for Android "
    "2.27.1.6 is a compatible update.</td></tr>"
    "<tr><td>Availability info:</td><td>This feature is available "
    "to some beta testers, and it's rolling out to more users over "
    "the coming weeks.</td></tr></table>"
    "<p>We discovered this with the WhatsApp beta for Android "
    "2.27.1.6 update.</p>")


# ------------------------------------------------------------- defaults

def test_wabetainfo_enabled_only_because_feed_verified():
    config = default_watchlist()
    assert config.enabled is False  # network still owner opt-in
    transport = FakeTransport({})
    assert build_live_producers(config, transport=transport) == []
    assert transport.requests == []

    wbi = _feed("wabetainfo-whatsapp-beta")
    assert wbi.enabled is True
    assert wbi.url == "https://wabetainfo.com/feed"
    assert wbi.parser == "whatsapp_beta"
    assert "UNOFFICIAL" in wbi.note
    assert "verified live 2026-12-23" in wbi.note
    # Unofficial beta teardown trusted below official sources.
    assert wbi.trust < _feed("telegram-bot-api-changelog").trust

    enabled = WatchlistConfig.from_dict(
        {**config.to_dict(), "enabled": True, "pypi_packages": []})
    names = [p.name for p in build_live_producers(
        enabled, transport=FakeTransport({}), env={},
        sleeper=lambda _s: None, clock=lambda: NOW)]
    assert "live:feed:wabetainfo-whatsapp-beta" in names
    assert not any("whatsapp-help" in n for n in names)
    assert not any("whatsapp-beta-changelogs" in n for n in names)


def test_whatsapp_help_stays_disabled_honestly():
    help_center = _feed("whatsapp-help-center")
    assert help_center.enabled is False
    assert help_center.url == "https://faq.whatsapp.com/"
    assert "403" in help_center.note
    assert "no RSS" in help_center.note
    changelogs = _feed("whatsapp-beta-changelogs")
    assert changelogs.enabled is False and changelogs.url == ""
    for watch in (help_center, changelogs):
        transport = FakeTransport({})
        fetcher = FeedFetcher(_client(transport), watch,
                              clock=lambda: NOW)
        assert fetcher() == [] and transport.requests == []


def test_parser_config_roundtrip_and_validation():
    config = default_watchlist()
    assert WatchlistConfig.from_dict(config.to_dict()) == config
    json.dumps(config.to_dict())
    legacy = WatchlistConfig.from_dict({"feeds": [{
        "name": "old", "url": "https://example.com/feed"}]})
    assert legacy.feeds[0].parser == ""  # pre-wave-32 JSON loads
    with pytest.raises(ValueError):
        FeedWatch(name="x", url="https://example.com/",
                  parser="scrape_everything")


# --------------------------------------------------------------- parser

def test_parser_reads_key_points_table():
    beta = parse_whatsapp_beta_feature(
        "WhatsApp is rolling out a tool to schedule messages on "
        "Android", "excerpt", _SCHEDULED_CONTENT)
    assert beta.feature == "Scheduled messages shortcut"
    assert beta.status == "rolling_out"
    assert beta.platforms == ("Android",)
    assert beta.versions == ("2.27.1.6",)
    assert "some beta testers" in beta.availability
    assert beta.maturity is Maturity.BETA
    assert "whatsapp scheduled messages shortcut" in \
        beta.capabilities()
    assert exported_parser is parse_whatsapp_beta_feature


def test_parser_title_fallback_multi_platform():
    beta = parse_whatsapp_beta_feature(
        "WhatsApp is rolling out email reminders on Android and iOS")
    assert beta.feature == "email reminders"
    assert beta.status == "rolling_out"
    assert beta.platforms == ("Android", "iOS")
    assert beta.versions == ()  # never invented


def test_parser_under_development_and_testing():
    dev = parse_whatsapp_beta_feature(
        "WhatsApp is working on a feature to pin multiple messages "
        "on Android",
        content="Compatibility: WhatsApp beta for Android 2.27.2.1 "
                "is a compatible update. This feature is under "
                "development, so it is not available to beta testers.")
    assert dev.status == "under_development"
    assert dev.maturity is Maturity.EXPERIMENTAL
    assert dev.versions == ("2.27.2.1",)
    assert "not available to beta testers" in dev.availability

    testing = parse_whatsapp_beta_feature(
        "WhatsApp is testing view-once text messages on iOS",
        content="Status: Testing Compatibility: WhatsApp beta for "
                "iOS 26.45.10.73 is a compatible update.")
    assert testing.status == "testing"
    assert testing.platforms == ("iOS",)
    assert testing.versions == ("26.45.10.73",)


def test_parser_body_prose_does_not_override_status():
    # Articles narrate history ("was testing, now rolling out");
    # only the table / title verb is status evidence.
    beta = parse_whatsapp_beta_feature(
        "WhatsApp is rolling out call screening on Android",
        content="WhatsApp was testing this for months. "
                "Feature: Call screening Status: Rolling out "
                "Compatibility: WhatsApp beta for Android 2.26.49.7 "
                "is a compatible update.")
    assert beta.status == "rolling_out"
    assert beta.feature == "Call screening"


def test_parse_feed_captures_content_encoded():
    items = parse_feed(_rss([(
        "WhatsApp is rolling out a tool to schedule messages on "
        "Android",
        "https://wabetainfo.com/whatsapp-is-rolling-out-a-tool-to-"
        "schedule-messages-on-android/",
        "https://wabetainfo.com/?p=50956", 1,
        "short excerpt", _SCHEDULED_CONTENT)]),
        "https://wabetainfo.com/feed")
    assert items[0]["summary"] == "short excerpt"
    assert "Scheduled messages shortcut" in items[0]["content"]
    assert items[0]["guid"] == "https://wabetainfo.com/?p=50956"


# -------------------------------------------------------------- fetcher

def test_beta_fetcher_enriches_signals_fake_transport():
    watch = _feed("wabetainfo-whatsapp-beta")
    rss = _rss([
        ("WhatsApp is rolling out a tool to schedule messages on "
         "Android",
         "https://wabetainfo.com/whatsapp-is-rolling-out-a-tool-to-"
         "schedule-messages-on-android/",
         "https://wabetainfo.com/?p=50956", 1,
         "A shortcut to schedule messages.", _SCHEDULED_CONTENT),
        ("WhatsApp is rolling out email reminders on Android and "
         "iOS",
         "https://wabetainfo.com/whatsapp-is-rolling-out-email-"
         "reminders-on-android-and-ios/",
         "https://wabetainfo.com/?p=50923", 3,
         "Email reminders for undelivered messages.", ""),
    ])
    transport = FakeTransport({watch.url: _resp(rss)})
    fetcher = FeedFetcher(_client(transport), watch,
                          clock=lambda: NOW)
    signals = fetcher()
    assert len(signals) == 2
    first = signals[0]
    assert first.maturity is Maturity.BETA  # not generic STABLE
    assert first.version == "2.27.1.6"
    assert first.trust == 0.7
    assert first.departments == ("community", "social")
    assert "status=rolling_out" in first.summary
    assert "whatsapp beta" in first.capabilities
    raw = dict(first.raw)
    assert raw["beta_feature"] == "Scheduled messages shortcut"
    assert raw["beta_status"] == "rolling_out"
    assert raw["beta_platforms"] == "Android"
    assert raw["beta_versions"] == "2.27.1.6"
    assert signals[1].version == ""
    assert dict(signals[1].raw)["beta_platforms"] == "Android,iOS"
    assert fetcher.last_scan["emitted"] == 2


def test_beta_status_change_reemits_identical_dedupes():
    watch = _feed("wabetainfo-whatsapp-beta")
    item = ("WhatsApp is testing email reminders on Android",
            "https://wabetainfo.com/x/", "guid-1", 1, "excerpt",
            "Feature: Email reminders Status: Testing")
    rolled = (item[0].replace("testing", "rolling out"), item[1],
              item[2], 1, "excerpt",
              "Feature: Email reminders Status: Rolling out")
    transport = FakeTransport({watch.url: [
        _resp(_rss([item])), _resp(_rss([item])),
        _resp(_rss([rolled]))]})
    fetcher = FeedFetcher(_client(transport), watch,
                          clock=lambda: NOW)
    first, again, changed = fetcher(), fetcher(), fetcher()
    assert again[0].external_id == first[0].external_id
    assert changed[0].external_id != first[0].external_id
    assert dict(changed[0].raw)["beta_status"] == "rolling_out"


def test_generic_feed_unchanged_by_beta_parser():
    watch = FeedWatch(name="generic",
                      url="https://example.com/feed.xml",
                      departments=("core",), trust=0.9)
    rss = _rss([("WhatsApp is rolling out something on Android",
                 "https://example.com/1", "g1", 1, "excerpt",
                 _SCHEDULED_CONTENT)])
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(rss)})),
        watch, clock=lambda: NOW)()
    assert signals[0].maturity is Maturity.STABLE
    assert signals[0].version == ""
    assert "beta_status" not in dict(signals[0].raw)
