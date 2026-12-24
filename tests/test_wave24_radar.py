"""Wave 24 builder D: research-verified radar watchlist defaults.

Every default URL was opened live on 2026-12-23 (evidence table in
docs/WAVE24_RADAR.md).  These tests use fake transport only -- no
real network -- with fixtures shaped like the real pages observed:
Discord undated h2 entries, Anthropic/Gemini dated headings,
OpenAI month headings, Python/FFmpeg RSS, Chrome/commits/tags
Atom, GitHub releases JSON.  Network stays OFF by default.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest

from nomorals.tech_radar.fetchers import (
    FeedFetcher, FeedWatch, FetchResponse, GitHubReleasesFetcher,
    HttpClient, RepoWatch, WatchlistConfig, build_live_producers,
    default_watchlist, parse_datetime, parse_feed)

NOW = 1_800_000_000.0  # 2027-01-15 UTC


def _dt(days_ago: float) -> datetime:
    return datetime.fromtimestamp(NOW - days_ago * 86400,
                                  tz=timezone.utc)


def _resp(body=b"", status=200, headers=None):
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
    elif isinstance(body, str):
        body = body.encode()
    return FetchResponse(status=status, body=body,
                         headers=headers or {})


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
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item


def _client(transport, **kw):
    kw.setdefault("sleeper", lambda _s: None)
    kw.setdefault("clock", lambda: NOW)
    return HttpClient(transport, **kw)


def _feed(name):
    return {f.name: f for f in default_watchlist().feeds}[name]


# ------------------------------------------------------- default shape

def test_defaults_network_off_and_every_entry_tagged():
    config = default_watchlist()
    assert config.enabled is False
    transport = FakeTransport({})
    assert build_live_producers(config, transport=transport) == []
    assert transport.requests == []

    names = [f.name for f in config.feeds]
    assert len(names) == len(set(names))
    for feed in config.feeds:
        assert feed.departments and feed.capabilities, feed.name
        assert 0.0 < feed.trust <= 1.0, feed.name
        assert feed.note, feed.name  # provenance note, always
        if feed.enabled:
            assert feed.url.startswith("https://"), feed.name
    repos = [r.repo for r in config.github_repos]
    assert len(repos) == len(set(repos))
    for repo in config.github_repos:
        assert repo.departments and repo.capabilities, repo.repo
        assert repo.note, repo.repo


def test_defaults_cover_departments_with_verified_sources():
    config = default_watchlist()
    feeds = {f.name: f for f in config.feeds}
    enabled = {n for n, f in feeds.items() if f.enabled}
    assert enabled == {
        "telegram-bot-api-changelog", "discord-developer-change-log",
        "anthropic-release-notes", "gemini-api-changelog",
        "openai-api-changelog", "openrouter-changelog-rss",
        "python-insider-rss", "ffmpeg-news-rss",
        "chrome-releases-atom", "whatsmeow-commits-atom",
        "tdlib-commits-atom", "discord-py-tags-atom",
        # wave 32: WABetaInfo RSS verified live, enabled w/ parser
        "wabetainfo-whatsapp-beta",
    }
    # Honest gaps ship disabled with notes, never guessed live URLs.
    for name in ("whatsapp-platform-changes",
                 "telegram-mtproto-layer-changelog",
                 "mt5-platform-updates", "telethon-upstream"):
        assert feeds[name].enabled is False, name
        assert feeds[name].note, name
    assert feeds["mt5-platform-updates"].url == ""
    assert feeds["telethon-upstream"].url == ""
    assert {r.repo for r in config.github_repos} == {
        "WhiskeySockets/Baileys", "aiogram/aiogram", "yt-dlp/yt-dlp",
        "microsoft/playwright", "telegramdesktop/tdesktop"}
    departments = set()
    for entry in list(config.feeds) + list(config.github_repos):
        if entry.enabled:
            departments.update(entry.departments)
    assert {"community", "social", "llm", "browser", "core",
            "voice"} <= departments
    # Unofficial WhatsApp protocol sources are labelled as such and
    # trusted below official platform changelogs.
    assert "UNOFFICIAL" in feeds["whatsmeow-commits-atom"].note
    baileys = {r.repo: r for r in config.github_repos}[
        "WhiskeySockets/Baileys"]
    assert "UNOFFICIAL" in baileys.note
    assert baileys.trust < feeds["telegram-bot-api-changelog"].trust


def test_default_config_roundtrips():
    config = default_watchlist()
    assert WatchlistConfig.from_dict(config.to_dict()) == config
    json.dumps(config.to_dict())  # JSON-serializable for owner file


def test_legacy_string_repos_still_work():
    config = WatchlistConfig(github_repos=("owner/repo",))
    assert config.github_repos == (RepoWatch(repo="owner/repo"),)
    assert WatchlistConfig.from_dict(config.to_dict()) == config
    legacy = WatchlistConfig.from_dict(
        {"github_repos": ["owner/repo"]})  # wave 23 JSON shape
    assert legacy == config
    with pytest.raises(ValueError):
        WatchlistConfig(github_repos=("not-a-repo",))
    with pytest.raises(ValueError):
        RepoWatch(repo="owner/repo", kind="bogus")


def test_enabled_defaults_build_one_producer_per_source():
    config = WatchlistConfig.from_dict(
        {**default_watchlist().to_dict(), "enabled": True,
         "pypi_packages": []})
    producers = build_live_producers(
        config, transport=FakeTransport({}), env={},
        sleeper=lambda _s: None, clock=lambda: NOW)
    names = [p.name for p in producers]
    # 13 enabled feeds (wave 32 added verified WABetaInfo) + 5
    # repos + 2 providers; disabled entries build nothing.
    assert len(names) == 20
    assert "live:github:WhiskeySockets/Baileys" in names
    assert "live:feed:discord-developer-change-log" in names
    assert not any("whatsapp-platform" in n for n in names)


# ------------------------------------------------------------ datetimes

def test_parse_datetime_ordinal_and_month_year():
    ordinal = parse_datetime("November 20th, 2026")
    plain = parse_datetime("November 20, 2026")
    assert ordinal == plain > 0
    assert parse_datetime(
        "November 20th, 2026, FFmpeg 9.1 \"Gauss\"") == plain
    month = parse_datetime("December, 2026")
    assert month == parse_datetime("December 1, 2026") > 0
    assert parse_datetime("December 2026") == month
    # No false dates invented from prose.
    assert parse_datetime("Bot API 10.5") == 0.0
    assert parse_datetime("Layer 225") == 0.0


# ------------------------------------------- fixtures shaped like real

def test_discord_undated_h2_entries_no_subheading_noise():
    html = """<html><body><h1>Change Log</h1>
<h2>Overflow Menus and Collapsibles</h2>
<p>New component types.</p>
<h3>Why Are We Making This Change?</h3><p>Reasons.</p>
<h4>Breaking Changes</h4><p>None.</p>
<h2>Channel Obfuscation is Now Live for All Bots</h2>
<p>Details.</p><h3>Migration</h3><p>Steps.</p>
</body></html>"""
    watch = _feed("discord-developer-change-log")
    transport = FakeTransport({watch.url: _resp(html)})
    signals = FeedFetcher(_client(transport), watch,
                          clock=lambda: NOW)()
    assert [s.name for s in signals] == [
        "discord-developer-change-log: Overflow Menus and "
        "Collapsibles",
        "discord-developer-change-log: Channel Obfuscation is "
        "Now Live for All Bots"]
    assert all(s.departments == ("community", "social")
               for s in signals)
    assert all(s.trust == 0.95 for s in signals)


def test_anthropic_and_gemini_dated_headings():
    recent = _dt(3).strftime("%B %d, %Y")
    older = _dt(30).strftime("%B %d, %Y")
    anthropic = (f"<html><body><h2>Release notes</h2>"
                 f"<h3>{recent}</h3><p>New model shipped.</p>"
                 f"<h3>{older}</h3><p>API change.</p></body></html>")
    watch = _feed("anthropic-release-notes")
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(anthropic)})),
        watch, clock=lambda: NOW)()
    assert len(signals) == 2
    assert signals[0].published_at == pytest.approx(NOW - 3 * 86400,
                                                    abs=86400)
    assert signals[0].departments == ("llm",)

    gemini = (f"<html><body><h2>{recent}</h2><p>Model update.</p>"
              f"<h2>{older}</h2><p>Deprecation.</p></body></html>")
    watch = _feed("gemini-api-changelog")
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(gemini)})),
        watch, clock=lambda: NOW)()
    assert len(signals) == 2
    assert signals[0].name.startswith("gemini-api-changelog:")


def test_openai_month_heading_reemits_on_content_change():
    month = _dt(5).strftime("%B, %Y")
    page_v1 = (f"<html><body><h3>New feature heading</h3>"
               f"<h2>Changelog</h2><h3>{month}</h3>"
               f"<p>Dec 21: first entry</p></body></html>")
    page_v2 = (f"<html><body><h3>New feature heading</h3>"
               f"<h2>Changelog</h2><h3>{month}</h3>"
               f"<p>Dec 21: first entry. Dec 22: second entry</p>"
               f"</body></html>")
    watch = _feed("openai-api-changelog")
    transport = FakeTransport(
        {watch.url: [_resp(page_v1), _resp(page_v2), _resp(page_v2)]})
    fetcher = FeedFetcher(_client(transport), watch,
                          clock=lambda: NOW)
    first, second, third = fetcher(), fetcher(), fetcher()
    assert len(first) == 1 and month in first[0].name
    # Same month heading, new content: new external_id (re-emit).
    assert second[0].external_id != first[0].external_id
    # Identical cycle still dedupes.
    assert third[0].external_id == second[0].external_id


def test_python_and_ffmpeg_rss_shapes():
    python_rss = f"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Python 3.16.0 alpha 3</title>
<link>https://blog.python.org/2026/12/python-3160-alpha-3/</link>
<guid>py-3160a3</guid><description>Release post</description>
<pubDate>{format_datetime(_dt(2))}</pubDate></item>
</channel></rss>"""
    watch = _feed("python-insider-rss")
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(python_rss)})),
        watch, clock=lambda: NOW)()
    assert len(signals) == 1
    assert "Python 3.16.0 alpha 3" in signals[0].name
    assert signals[0].departments == ("core",)

    ffmpeg_rss = f"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>{_dt(4).strftime('%B')} {_dt(4).day}th, """
    ffmpeg_rss += f"""{_dt(4).year}, FFmpeg 9.1 "Gauss"</title>
<link>https://ffmpeg.org/index.html#news</link>
<guid>ffmpeg-91</guid><description>Release</description>
<pubDate>{format_datetime(_dt(4))}</pubDate></item>
</channel></rss>"""
    watch = _feed("ffmpeg-news-rss")
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(ffmpeg_rss)})),
        watch, clock=lambda: NOW)()
    assert len(signals) == 1
    assert signals[0].published_at == pytest.approx(NOW - 4 * 86400)


def test_chrome_and_github_atom_feed_shapes():
    atom = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>Chrome Releases</title>
<entry><title>Stable Channel Update for Desktop</title>
<link href="https://chromereleases.googleblog.com/2026/12/stable.html"/>
<id>tag:blogger.com,1999:blog-1.post-2</id>
<updated>{_dt(1).isoformat()}</updated>
<summary>Chrome 160 rolls out.</summary></entry></feed>"""
    watch = _feed("chrome-releases-atom")
    assert "redirect=false" in watch.url  # stale-Feedburner dodge
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(atom)})),
        watch, clock=lambda: NOW)()
    assert len(signals) == 1
    assert signals[0].departments == ("browser",)

    commits = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>Recent Commits to whatsmeow:main</title>
<entry><title>Update proto to latest WhatsApp version</title>
<link href="https://github.com/tulir/whatsmeow/commit/abc"/>
<id>tag:github.com,2008:Grit::Commit/abc</id>
<updated>{_dt(1).isoformat()}</updated>
<summary>proto update</summary></entry></feed>"""
    watch = _feed("whatsmeow-commits-atom")
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(commits)})),
        watch, clock=lambda: NOW)()
    assert len(signals) == 1
    assert signals[0].kind.value == "protocol_layer"
    assert signals[0].trust == 0.8

    tags = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<title>Tags from discord.py</title>
<entry><title>v2.7.1</title>
<link href="https://github.com/Rapptz/discord.py/releases/tag/v2.7.1"/>
<id>tag:github.com,2008:Repository/41179827/v2.7.1</id>
<updated>{_dt(6).isoformat()}</updated></entry></feed>"""
    watch = _feed("discord-py-tags-atom")
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(tags)})),
        watch, clock=lambda: NOW)()
    assert len(signals) == 1 and "v2.7.1" in signals[0].name


def test_openrouter_rss_shape():
    rss = f"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title><![CDATA[December 3, 2026]]></title>
<link>https://openrouter.ai/docs/changelog#december-3-2026</link>
<guid>14a25a4be463e48e</guid>
<description>New endpoints</description>
<pubDate>{format_datetime(_dt(2))}</pubDate></item>
</channel></rss>"""
    watch = _feed("openrouter-changelog-rss")
    signals = FeedFetcher(
        _client(FakeTransport({watch.url: _resp(rss)})),
        watch, clock=lambda: NOW)()
    assert len(signals) == 1
    assert signals[0].departments == ("llm",)


def test_github_repo_watch_tags_flow_into_signals():
    payload = [{
        "tag_name": "v7.3.0", "name": "v7.3.0", "draft": False,
        "prerelease": False,
        "published_at": _dt(2).isoformat(),
        "html_url": "https://github.com/WhiskeySockets/Baileys/"
                    "releases/tag/v7.3.0",
        "body": "Offer buttons; WhatsApp broke copy code buttons.",
    }]
    url = ("https://api.github.com/repos/WhiskeySockets/Baileys"
           "/releases?per_page=20")
    watch = {r.repo: r for r in default_watchlist().github_repos}[
        "WhiskeySockets/Baileys"]
    fetcher = GitHubReleasesFetcher(
        _client(FakeTransport({url: _resp(payload)})), watch,
        clock=lambda: NOW)
    signals = fetcher()
    assert len(signals) == 1
    assert signals[0].departments == ("community", "social")
    assert signals[0].capabilities == (
        "whatsapp protocol", "whatsapp web")
    assert signals[0].trust == 0.8
    assert signals[0].version == "7.3.0"


def test_markdown_undated_top_level_only():
    markdown = ("# Changelog\n\n## 1.2.0\n\n### Added\n\n- thing\n\n"
                "## 1.1.0\n\n### Fixed\n\n- other\n")
    items = parse_feed(markdown, "https://example.com/CHANGELOG.md")
    assert [i["title"] for i in items] == ["1.2.0", "1.1.0"]


def test_disabled_default_entries_fetch_nothing():
    for name in ("whatsapp-platform-changes",
                 "telegram-mtproto-layer-changelog",
                 "mt5-platform-updates", "telethon-upstream"):
        watch = _feed(name)
        transport = FakeTransport({})
        fetcher = FeedFetcher(_client(transport), watch,
                              clock=lambda: NOW)
        assert fetcher() == []
        assert transport.requests == []
        assert "skipped" in fetcher.last_scan
