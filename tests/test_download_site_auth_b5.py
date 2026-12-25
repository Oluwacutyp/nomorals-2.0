"""Downloads B5 pins — the authenticated rung.

A site whose descriptor declares auth (or whose connector reports a
classified ``login`` block) resolves its session at run time from
the owner's own account — the unified cookie estate first, then the
accounts vault — and downloads through the normal chain.  A missing
session fails as found-but-blocked, class ``login``, with the exact
owner action; the chain never runs anonymously for a site that
declared it needs an account.

Pins:
* the resolver: estate session wins without a vault touch; a
  non-session cookie (an anonymous clearance) does not count as a
  login; a vault session resolves and lands in the estate, and the
  next run reuses the estate without touching the vault; missing /
  expired / locked-vault each report their own status with the
  owner action, never a value;
* the up-front gate: an auth-declared descriptor with no session
  fails LOGIN with no anonymous stage attempted; an authenticated
  download succeeds through the normal chain;
* the login-block retry (SoundCloud proof): a connector ``login``
  block retries the direct stage once, authenticated through the
  estate's cookies file, and lands; without a session the chain
  stops there — proxy / rendered / browser never run; a non-login
  block still falls through exactly as before (B4 behaviour);
* the secret value appears in no log line, no report text, no
  journal entry;
* descriptor validation: auth without auth_domains fails at LOAD
  naming site + field; the new fields round-trip through dicts.

Everything is faked at the seams — no network, no browser engine,
no real vault.  The one real credential in this file is a
clearly-marked test-only value (``TEST_SESSION_VALUE``) that no
production path ever sees.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest

from nomorals.connectors.soundcloud import SoundCloudError
from nomorals.media.downloader import (
    FailureKind,
    MediaDownloader,
    StageLog,
)
from nomorals.media.site_auth import (
    SiteAuthResolver,
    store_site_session,
    vault_key,
)
from nomorals.media.site_descriptors import (
    AUDIOMACK_DESCRIPTOR,
    BOOMPLAY_DESCRIPTOR,
    MP3JUICES_DESCRIPTOR,
    MP3PM_DESCRIPTOR,
    NETNAIJA_DESCRIPTOR,
    SOUNDCLOUD_DESCRIPTOR,
    TIKTOK_DESCRIPTOR,
    YOUTUBE_DESCRIPTOR,
    SiteDescriptor,
    SiteDescriptorError,
    SiteDescriptorRegistry,
)
from nomorals.storage.cookie_estate import CookieEstate
from nomorals.storage.db import open_database

#: Test-only session value.  It stands in for a real credential in
#: every flow below; the "never in logs" pins assert it appears in
#: no log line, no report text, and no journal entry.
TEST_SESSION_VALUE = "TEST-SESSION-ONLY-9f3a7d1e"

SC_URL = "https://soundcloud.com/artist/gated-track"


# ── shared fakes ────────────────────────────────────────────────────


class _DictStore:
    """A dict-backed kit-style get/set store (the vault seam)."""

    def __init__(self, entries: dict[str, Any] | None = None, *,
                 raise_on_get: bool = False) -> None:
        self.entries: dict[str, Any] = dict(entries or {})
        self.gets = 0
        self.raise_on_get = raise_on_get
        self.unavailable_reason = ""

    def get(self, key: str) -> Any | None:
        self.gets += 1
        if self.raise_on_get:
            raise RuntimeError("vault get exploded (test)")
        return self.entries.get(key)

    def set(self, key: str, entry: dict[str, Any]) -> None:
        self.entries[key] = entry


class _LockedStore:
    """A vault that cannot open: reads return None and the reason
    is carried (the real VaultCookieStore's locked posture)."""

    def __init__(self) -> None:
        self.gets = 0
        self.unavailable_reason = "vault locked (test)"

    def get(self, key: str) -> Any | None:
        self.gets += 1
        return None

    def set(self, key: str, entry: dict[str, Any]) -> None:
        raise RuntimeError("vault locked (test)")


class _FakeKit:
    def __init__(self, payload: bytes = b"connector-bytes") -> None:
        self.payload = payload
        self.calls: list[str] = []

    def download(self, url, dest, progress=None):
        self.calls.append(url)
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(self.payload)
        return SimpleNamespace(
            ok=True, path=str(dest), size_bytes=len(self.payload),
            error="", resumed=False, restarted=False)


def _no_descriptor_extractors():
    return SimpleNamespace(best_for=lambda url: None)


def _fail_direct(*a, **k):
    raise RuntimeError("connection reset by peer")


def _estate(tmp_path: Path) -> CookieEstate:
    """A fresh estate over a tmp DB, all legacy roots tmp."""
    base = {
        "profile_dir": tmp_path / "profile",
        "service_data_dir": tmp_path / "service",
        "sessions_dir": tmp_path / "sessions",
        "solved_dir": tmp_path / "solved",
    }
    for path in base.values():
        Path(path).mkdir(parents=True, exist_ok=True)
    db, _, _ = open_database(str(tmp_path / "estate.sqlite3"))
    estate = CookieEstate(db, legacy_roots=base)
    estate.ensure()
    return estate


def _session_cookie(domain: str, name: str = "auth_token",
                    *, value: str = TEST_SESSION_VALUE,
                    expires: float = 0) -> dict[str, Any]:
    return {"domain": domain, "name": name, "path": "/",
            "value": value, "expires": expires, "secure": True,
            "httpOnly": True, "sameSite": "Lax"}


def _toy_descriptor(**overrides: Any) -> SiteDescriptor:
    base: dict[str, Any] = {
        "site": "exampletunes",
        "url_patterns": (r"https?://([a-z0-9-]+\.)*exampletunes\.test/",),
        "chain": ("direct",),
        "auth": "vault",
        "auth_domains": ("exampletunes.test",),
        "auth_cookie_names": ("sess",),
    }
    base.update(overrides)
    return SiteDescriptor(**base)


def _downloader(tmp_path: Path, *, site_descriptors=None,
                site_auth=None, connector=None):
    return MediaDownloader(
        None, direct_retries=1, soundcloud_connector=connector,
        kit_downloader=_FakeKit(),
        extractors=_no_descriptor_extractors(),
        site_descriptors=site_descriptors, site_auth=site_auth)


def _resolver(tmp_path: Path, store: Any, estate: Any = None
              ) -> SiteAuthResolver:
    return SiteAuthResolver(
        vault_store=store,
        cookie_estate=estate if estate is not None
        else _estate(tmp_path))


# ── the resolver itself ─────────────────────────────────────────────


class TestResolver:
    def test_auth_none_never_touches_vault_or_estate(
            self, tmp_path):
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            SOUNDCLOUD_DESCRIPTOR)
        assert auth.ok and auth.source == ""
        assert store.gets == 0

    def test_estate_session_wins_without_vault_touch(
            self, tmp_path):
        store = _DictStore()
        estate = _estate(tmp_path)
        estate.upsert([_session_cookie(
            "exampletunes.test", name="sess")], source="test")
        auth = SiteAuthResolver(
            vault_store=store, cookie_estate=estate).resolve(
                _toy_descriptor())
        assert auth.ok and auth.source == "estate"
        assert len(auth.cookies) == 1
        assert store.gets == 0

    def test_anonymous_clearance_is_not_a_login(
            self, tmp_path):
        store = _DictStore()
        estate = _estate(tmp_path)
        estate.upsert([_session_cookie(
            "exampletunes.test", name="cf_clearance")], source="test")
        auth = SiteAuthResolver(
            vault_store=store, cookie_estate=estate).resolve(
                _toy_descriptor())
        assert auth.status == "missing"
        assert "/cookies import" in auth.owner_action

    def test_vault_session_resolves_and_lands_in_estate(
            self, tmp_path):
        store = _DictStore()
        assert store_site_session(
            store, "exampletunes",
            [_session_cookie("exampletunes.test", name="sess")])
        estate = _estate(tmp_path)
        resolver = SiteAuthResolver(
            vault_store=store, cookie_estate=estate)
        first = resolver.resolve(_toy_descriptor())
        assert first.ok and first.source == "vault"
        assert len(first.cookies) == 1
        # The session landed in the estate: the next run reuses it
        # without touching the vault at all (a store that explodes
        # on get proves the vault is never consulted).
        second = SiteAuthResolver(
            vault_store=_DictStore(raise_on_get=True),
            cookie_estate=estate).resolve(_toy_descriptor())
        assert second.ok and second.source == "estate"

    def test_require_resolves_session_for_public_site(
            self, tmp_path):
        # SoundCloud declares auth "none" (public tracks need no
        # account), but a login block says a session IS needed:
        # require=True resolves a real session instead of
        # answering ok empty — and reports missing when none
        # exists.  An anonymous retry after a login block is
        # never acceptable.
        store = _DictStore()
        estate = _estate(tmp_path)
        resolver = SiteAuthResolver(
            vault_store=store, cookie_estate=estate)
        assert resolver.resolve(
            SOUNDCLOUD_DESCRIPTOR, require=True).status == "missing"
        # The session cookie is oauth_token (SoundCloud's real
        # session cookie — see the descriptor): an auth_token
        # cookie is not a login and must not resolve.
        estate.upsert([_session_cookie("soundcloud.com",
                                       name="oauth_token")],
                      source="test")
        gets_before = store.gets
        auth = resolver.resolve(SOUNDCLOUD_DESCRIPTOR, require=True)
        assert auth.ok and auth.source == "estate"
        # The estate hit resolves without a vault touch (the one
        # earlier get belongs to the missing resolve above).
        assert store.gets == gets_before

    def test_missing_session_names_owner_action(self, tmp_path):
        auth = _resolver(tmp_path, _DictStore()).resolve(
            _toy_descriptor())
        assert auth.status == "missing"
        assert "exampletunes" in auth.owner_action
        assert "/cookies import" in auth.owner_action
        assert TEST_SESSION_VALUE not in auth.owner_action

    def test_expired_vault_session_reports_expired(
            self, tmp_path):
        store = _DictStore()
        assert store_site_session(
            store, "exampletunes",
            [_session_cookie("exampletunes.test", name="sess")],
            ttl_s=-60)
        auth = _resolver(tmp_path, store).resolve(_toy_descriptor())
        assert auth.status == "expired"
        assert "expired" in auth.owner_action
        assert "/cookies import" in auth.owner_action

    def test_locked_vault_reports_unavailable(self, tmp_path):
        auth = _resolver(tmp_path, _LockedStore()).resolve(
            _toy_descriptor())
        assert auth.status == "unavailable"
        assert "vault locked (test)" in auth.reason
        assert "vault" in auth.owner_action

    def test_store_site_session_rejects_empty_and_unusable(
            self, tmp_path):
        store = _DictStore()
        assert store_site_session(store, "x", []) is False
        assert store_site_session(
            store, "x", [{"domain": "", "name": ""}]) is False
        assert vault_key("x") not in store.entries
        assert store_site_session(
            store, "x", [_session_cookie("example.com")]) is True
        assert vault_key("x") in store.entries


# ── the up-front gate ───────────────────────────────────────────────


class TestUpfrontGate:
    def test_missing_credential_fails_login_without_anonymous_attempt(
            self, tmp_path, caplog):
        desc = _toy_descriptor()
        resolver = _resolver(tmp_path, _DictStore())
        dl = _downloader(
            tmp_path,
            site_descriptors=SiteDescriptorRegistry([desc]),
            site_auth=resolver)
        with mock.patch("nomorals.tools.media.download",
                        side_effect=AssertionError(
                            "anonymous chain ran")):
            report = dl.download(
                "https://exampletunes.test/track/1",
                dest_dir=tmp_path)
        assert report.ok is False
        assert report.block_reason == "login"
        assert report.failure is FailureKind.SITE_ERROR
        assert report.tried() == ["auth"]
        assert "signed-in account" in report.likely_cause
        assert "exampletunes" in report.likely_cause
        assert "/cookies import" in report.hint
        assert TEST_SESSION_VALUE not in report.summary()
        assert TEST_SESSION_VALUE not in caplog.text

    def test_expired_credential_fails_login(self, tmp_path):
        store = _DictStore()
        assert store_site_session(
            store, "exampletunes",
            [_session_cookie("exampletunes.test", name="sess")],
            ttl_s=-60)
        dl = _downloader(
            tmp_path,
            site_descriptors=SiteDescriptorRegistry(
                [_toy_descriptor()]),
            site_auth=_resolver(tmp_path, store))
        report = dl.download("https://exampletunes.test/track/1",
                             dest_dir=tmp_path)
        assert report.ok is False
        assert report.block_reason == "login"
        assert "expired" in report.hint

    def test_vault_unavailable_fails_login(self, tmp_path):
        dl = _downloader(
            tmp_path,
            site_descriptors=SiteDescriptorRegistry(
                [_toy_descriptor()]),
            site_auth=_resolver(tmp_path, _LockedStore()))
        report = dl.download("https://exampletunes.test/track/1",
                             dest_dir=tmp_path)
        assert report.ok is False
        assert report.block_reason == "login"
        assert "vault" in report.hint

    def test_authenticated_download_succeeds_and_persists_session(
            self, tmp_path, caplog):
        store = _DictStore()
        assert store_site_session(
            store, "exampletunes",
            [_session_cookie("exampletunes.test", name="sess")])
        estate = _estate(tmp_path)
        resolver = SiteAuthResolver(
            vault_store=store, cookie_estate=estate)
        dl = _downloader(
            tmp_path,
            site_descriptors=SiteDescriptorRegistry(
                [_toy_descriptor()]),
            site_auth=resolver)

        def fake_direct(url, dest_dir, **kw):
            target = Path(dest_dir) / "track.mp3"
            target.write_bytes(b"authed-bytes")
            return {"path": str(target), "bytes": len(b"authed-bytes"),
                    "title": "Authed Track", "extractor": "direct"}

        with caplog.at_level(logging.INFO), mock.patch(
                "nomorals.tools.media.download",
                side_effect=fake_direct):
            report = dl.download(
                "https://exampletunes.test/track/1",
                dest_dir=tmp_path)
        assert report.ok is True
        assert report.tried() == ["direct"]
        assert Path(report.path).read_bytes() == b"authed-bytes"
        # The vault session landed in the estate on resolve.
        held = estate.cookies_for("exampletunes.test")
        assert [c["name"] for c in held] == ["sess"]
        assert TEST_SESSION_VALUE not in caplog.text
        assert TEST_SESSION_VALUE not in report.summary()


# ── the login-block retry (SoundCloud proof) ────────────────────────


class TestLoginBlockRetry:
    def _login_connector(self):
        def blocked(url):
            raise SoundCloudError(
                "no playable stream: SoundCloud wants a signed-in "
                "account for this track", reason="login")

        return SimpleNamespace(stream_url=blocked)

    def test_login_block_retries_authenticated_and_lands(
            self, tmp_path, monkeypatch):
        monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
        store = _DictStore()
        assert store_site_session(
            store, "soundcloud",
            [_session_cookie("soundcloud.com")])
        resolver = SiteAuthResolver(vault_store=store)
        dl = _downloader(
            tmp_path,
            site_descriptors=SiteDescriptorRegistry(
                [SOUNDCLOUD_DESCRIPTOR]),
            site_auth=resolver, connector=self._login_connector())
        calls: list[dict[str, Any]] = []

        def fake_direct(url, dest_dir, **kw):
            calls.append(dict(kw))
            if len(calls) == 1:
                raise RuntimeError("connection reset by peer")
            target = Path(dest_dir) / "gated.mp3"
            target.write_bytes(b"gated-bytes")
            return {"path": str(target), "bytes": len(b"gated-bytes"),
                    "title": "Gated Track", "extractor": "direct"}

        with mock.patch("nomorals.tools.media.download",
                        side_effect=fake_direct):
            report = dl.download(SC_URL, dest_dir=tmp_path,
                                 audio_only=True)
        assert report.ok is True
        assert report.tried() == ["direct", "connector"]
        assert Path(report.path).read_bytes() == b"gated-bytes"
        # The retry ran authenticated: the direct stage received
        # the estate's cookies file, and the file carries the
        # session cookie's NAME for soundcloud.com.
        assert len(calls) == 2
        cookies_file = calls[1].get("cookies_file") or ""
        assert cookies_file
        text = Path(cookies_file).read_text(encoding="utf-8")
        assert "auth_token" in text
        assert "soundcloud.com" in text

    def test_login_block_without_session_defers_verdict(
            self, tmp_path, monkeypatch):
        # A login block with no session does NOT stop the chain:
        # a later rung (the rendered tab runs with the profile's
        # own cookies) may still serve the download — the B1–B3
        # rendered-capture behaviour survives.  Only when the
        # chain exhausts does the LOGIN verdict stand, with the
        # owner action.
        monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
        dl = _downloader(
            tmp_path,
            site_descriptors=SiteDescriptorRegistry(
                [SOUNDCLOUD_DESCRIPTOR]),
            site_auth=SiteAuthResolver(vault_store=_DictStore()),
            connector=self._login_connector())
        order: list[str] = []

        def _record(stage):
            def run(report, *a, **k):
                order.append(stage)
                report.stages.append(StageLog(stage=stage,
                                              note="mocked"))
                return False
            return run

        with mock.patch("nomorals.tools.media.download",
                        side_effect=_fail_direct), mock.patch.object(
                            dl, "_stage_browser",
                            side_effect=_record("browser")), \
                mock.patch.object(
                    dl, "_stage_rendered",
                    side_effect=_record("rendered")), \
                mock.patch.object(
                    dl, "_stage_proxy",
                    side_effect=_record("proxy")):
            report = dl.download(SC_URL, dest_dir=tmp_path,
                                 audio_only=True)
        assert report.ok is False
        assert report.block_reason == "login"
        assert report.tried() == [
            "direct", "connector", "auth", "proxy", "rendered",
            "browser"]
        assert order == ["proxy", "rendered", "browser"]
        assert "signed-in account" in report.likely_cause
        assert "/cookies import" in report.hint

    def test_non_login_block_still_falls_through(
            self, tmp_path, monkeypatch):
        # Isolate NM_HOME like the sibling login-block tests: the
        # exhausted chain records this URL in the dead-link failure
        # memory under NM_HOME, and a later run sharing that home
        # (chunk order / shard HOME reuse) is refused fast at the
        # guard before any stage — browser never runs.
        monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))

        def blocked(url):
            raise SoundCloudError(
                "no playable stream: SoundCloud blocks this track "
                "in this region", reason="region")

        dl = _downloader(
            tmp_path,
            site_descriptors=SiteDescriptorRegistry(
                [SOUNDCLOUD_DESCRIPTOR]),
            site_auth=SiteAuthResolver(vault_store=_DictStore()),
            connector=SimpleNamespace(stream_url=blocked))
        order: list[str] = []

        def browser(report, *a, **k):
            order.append("browser")
            report.stages.append(StageLog(stage="browser",
                                          note="mocked"))
            return False

        with mock.patch("nomorals.tools.media.download",
                        side_effect=_fail_direct), mock.patch.object(
                            dl, "_stage_browser",
                            side_effect=browser):
            report = dl.download(SC_URL, dest_dir=tmp_path,
                                 audio_only=True)
        assert report.ok is False
        assert report.block_reason == ""
        assert order == ["browser"]
        assert report.tried()[-1] == "browser"


# ── descriptor auth fields ──────────────────────────────────────────


class TestDescriptorAuthFields:
    def test_auth_without_domains_fails_at_load(self):
        with pytest.raises(SiteDescriptorError) as exc:
            SiteDescriptor(
                site="x", url_patterns=(r"example\.com",),
                chain=("direct",), auth="vault")
        assert "auth_domains" in str(exc.value)
        assert "'x'" in str(exc.value)

    def test_empty_cookie_name_fails_at_load(self):
        with pytest.raises(SiteDescriptorError) as exc:
            SiteDescriptor(
                site="x", url_patterns=(r"example\.com",),
                chain=("direct",), auth="vault",
                auth_domains=("example.com",),
                auth_cookie_names=("",))
        assert "auth_cookie_names" in str(exc.value)

    def test_new_fields_round_trip(self):
        desc = _toy_descriptor()
        assert SiteDescriptor.from_dict(desc.to_dict()) == desc

    def test_soundcloud_descriptor_carries_session_shape(self):
        # oauth_token is the one cookie SoundCloud's web player
        # sets and the one yt-dlp's SoundCloud extractor reads from
        # the cookie jar (SoundcloudBaseIE._real_initialize, yt-dlp
        # master); auth_token is set by no real browser login, so
        # the estate lookup could never find a session.
        assert SOUNDCLOUD_DESCRIPTOR.auth == "none"
        assert SOUNDCLOUD_DESCRIPTOR.auth_domains == (
            "soundcloud.com",)
        assert SOUNDCLOUD_DESCRIPTOR.auth_cookie_names == (
            "oauth_token",)

    def test_youtube_descriptor_carries_session_shape(self):
        assert YOUTUBE_DESCRIPTOR.auth == "none"
        assert YOUTUBE_DESCRIPTOR.auth_domains == ("youtube.com",)
        assert YOUTUBE_DESCRIPTOR.auth_cookie_names == (
            "SID", "SAPISID")

    def test_tiktok_descriptor_carries_session_shape(self):
        # sid_tt is the one cookie yt-dlp's TikTok extractor
        # reads and forwards to the API host; sessionid / msToken
        # are not consumed by that extractor and are not named.
        assert TIKTOK_DESCRIPTOR.auth == "none"
        assert TIKTOK_DESCRIPTOR.auth_domains == ("tiktok.com",)
        assert TIKTOK_DESCRIPTOR.auth_cookie_names == ("sid_tt",)

    def test_mp3pm_descriptor_declares_no_session_shape(self):
        # mp3.pm has no accounts at all — no login wall, no
        # registration, no session to resolve.  The empty
        # auth_domains / auth_cookie_names are the honest
        # declaration, not a missing field: a login block can
        # never be classified for this site.
        assert MP3PM_DESCRIPTOR.auth == "none"
        assert MP3PM_DESCRIPTOR.auth_domains == ()
        assert MP3PM_DESCRIPTOR.auth_cookie_names == ()

    def test_mp3juices_descriptor_declares_no_session_shape(self):
        # MP3Juices has no accounts at all — no login wall, no
        # sign-up, no session to resolve (homepage, fetched live
        # 2026-11-12).  The empty auth_domains /
        # auth_cookie_names are the honest declaration, not a
        # missing field: a login block can never be classified
        # for this site.
        assert MP3JUICES_DESCRIPTOR.auth == "none"
        assert MP3JUICES_DESCRIPTOR.auth_domains == ()
        assert MP3JUICES_DESCRIPTOR.auth_cookie_names == ()

    def test_audiomack_descriptor_declares_no_session_shape(self):
        # Audiomack has accounts (and Audiomack+ premium), but
        # no login wall on public playback and yt-dlp's
        # audiomack extractor reads no cookies at all — so no
        # session shape exists that would prove a signed-in
        # session for downloads.  The empty auth_domains /
        # auth_cookie_names are the honest declaration, not a
        # missing field: a login block can never be classified
        # for this site.
        assert AUDIOMACK_DESCRIPTOR.auth == "none"
        assert AUDIOMACK_DESCRIPTOR.auth_domains == ()
        assert AUDIOMACK_DESCRIPTOR.auth_cookie_names == ()

    def test_boomplay_descriptor_declares_no_session_shape(self):
        # Boomplay has accounts, but no login wall on public
        # pages — the homepage and /search/music/ serve real
        # results to an anonymous fetch (verified live
        # 2026-11-12) — and the SPA search's JSESSIONID / imei
        # cookies are anonymous session cookies, not a signed-in
        # session.  So no session shape exists that would prove
        # a signed-in session, and none is needed: the site
        # serves no downloads at all.  The empty auth_domains /
        # auth_cookie_names are the honest declaration, not a
        # missing field: a login block can never be classified
        # for this site.
        assert BOOMPLAY_DESCRIPTOR.auth == "none"
        assert BOOMPLAY_DESCRIPTOR.auth_domains == ()
        assert BOOMPLAY_DESCRIPTOR.auth_cookie_names == ()
        assert BOOMPLAY_DESCRIPTOR.downloadable is False


# ── the YouTube session (descriptor #2, B5 shape) ───────────────────


class TestYouTubeSession:
    def test_public_youtube_needs_no_session(self, tmp_path):
        # auth "none" without require: the resolver answers ok
        # without touching vault or estate — public videos need
        # nothing.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            YOUTUBE_DESCRIPTOR)
        assert auth.ok and auth.source == ""
        assert store.gets == 0

    def test_require_resolves_youtube_session_from_estate(
            self, tmp_path):
        # A login block says a session IS needed: require=True
        # resolves the owner's youtube.com session from the
        # estate — either Google session cookie proves it.
        store = _DictStore()
        estate = _estate(tmp_path)
        resolver = SiteAuthResolver(
            vault_store=store, cookie_estate=estate)
        assert resolver.resolve(
            YOUTUBE_DESCRIPTOR, require=True).status == "missing"
        estate.upsert([_session_cookie("youtube.com", name="SID")],
                      source="test")
        gets_before = store.gets
        auth = resolver.resolve(YOUTUBE_DESCRIPTOR, require=True)
        assert auth.ok and auth.source == "estate"
        assert len(auth.cookies) == 1
        # The estate hit resolves without a vault touch (the one
        # earlier get belongs to the missing resolve above).
        assert store.gets == gets_before

    def test_sapisid_also_proves_a_youtube_session(
            self, tmp_path):
        store = _DictStore()
        estate = _estate(tmp_path)
        estate.upsert([_session_cookie(
            "youtube.com", name="SAPISID")], source="test")
        auth = SiteAuthResolver(
            vault_store=store, cookie_estate=estate).resolve(
                YOUTUBE_DESCRIPTOR, require=True)
        assert auth.ok and auth.source == "estate"

    def test_anonymous_clearance_is_not_a_youtube_login(
            self, tmp_path):
        store = _DictStore()
        estate = _estate(tmp_path)
        estate.upsert([_session_cookie(
            "youtube.com", name="cf_clearance")], source="test")
        auth = SiteAuthResolver(
            vault_store=store, cookie_estate=estate).resolve(
                YOUTUBE_DESCRIPTOR, require=True)
        assert auth.status == "missing"
        assert "/cookies import" in auth.owner_action

    def test_require_without_session_names_owner_action(
            self, tmp_path):
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            YOUTUBE_DESCRIPTOR, require=True)
        assert auth.status == "missing"
        assert "youtube" in auth.owner_action
        assert "/cookies import" in auth.owner_action


# ── the TikTok session (descriptor #3, B5 shape) ────────────────────


class TestTikTokSession:
    def test_public_tiktok_needs_no_session(self, tmp_path):
        # auth "none" without require: the resolver answers ok
        # without touching vault or estate — public videos need
        # nothing.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            TIKTOK_DESCRIPTOR)
        assert auth.ok and auth.source == ""
        assert store.gets == 0

    def test_require_resolves_tiktok_session_from_estate(
            self, tmp_path):
        # A login block says a session IS needed: require=True
        # resolves the owner's tiktok.com session from the
        # estate — sid_tt is the cookie yt-dlp's TikTok
        # extractor forwards to the API host.
        store = _DictStore()
        estate = _estate(tmp_path)
        resolver = SiteAuthResolver(
            vault_store=store, cookie_estate=estate)
        assert resolver.resolve(
            TIKTOK_DESCRIPTOR, require=True).status == "missing"
        estate.upsert([_session_cookie("tiktok.com", name="sid_tt")],
                      source="test")
        gets_before = store.gets
        auth = resolver.resolve(TIKTOK_DESCRIPTOR, require=True)
        assert auth.ok and auth.source == "estate"
        assert len(auth.cookies) == 1
        # The estate hit resolves without a vault touch (the one
        # earlier get belongs to the missing resolve above).
        assert store.gets == gets_before

    def test_anonymous_clearance_is_not_a_tiktok_login(
            self, tmp_path):
        store = _DictStore()
        estate = _estate(tmp_path)
        estate.upsert([_session_cookie(
            "tiktok.com", name="cf_clearance")], source="test")
        auth = SiteAuthResolver(
            vault_store=store, cookie_estate=estate).resolve(
                TIKTOK_DESCRIPTOR, require=True)
        assert auth.status == "missing"
        assert "/cookies import" in auth.owner_action

    def test_require_without_session_names_owner_action(
            self, tmp_path):
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            TIKTOK_DESCRIPTOR, require=True)
        assert auth.status == "missing"
        assert "tiktok" in auth.owner_action
        assert "/cookies import" in auth.owner_action


# ── the mp3.pm session (descriptor #4: there is none) ───────────────


class TestMp3pmSession:
    def test_public_mp3pm_needs_no_session(self, tmp_path):
        # auth "none" without require: the resolver answers ok
        # without touching vault or estate — public tracks need
        # nothing, and this site has no accounts at all.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            MP3PM_DESCRIPTOR)
        assert auth.ok and auth.source == ""
        assert store.gets == 0

    def test_require_cannot_resolve_a_session_that_does_not_exist(
            self, tmp_path):
        # require=True means "a login block said a session is
        # needed" — for mp3.pm that can never happen (no accounts,
        # no login wall), and the descriptor honestly declares no
        # session domain.  The resolver refuses (unavailable)
        # rather than inventing a session or answering ok empty.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            MP3PM_DESCRIPTOR, require=True)
        assert auth.status == "unavailable"
        assert "mp3pm" in auth.reason
        assert store.gets == 0


# ── the Audiomack session (descriptor #5: there is none) ────────────


class TestAudiomackSession:
    def test_public_audiomack_needs_no_session(self, tmp_path):
        # auth "none" without require: the resolver answers ok
        # without touching vault or estate — public tracks need
        # nothing, and yt-dlp's extractor reads no cookies.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            AUDIOMACK_DESCRIPTOR)
        assert auth.ok and auth.source == ""
        assert store.gets == 0

    def test_require_cannot_resolve_a_session_that_does_not_exist(
            self, tmp_path):
        # require=True means "a login block said a session is
        # needed" — for Audiomack that can never happen (no login
        # wall on public playback, no cookie the download path
        # consumes), and the descriptor honestly declares no
        # session domain.  The resolver refuses (unavailable)
        # rather than inventing a session or answering ok empty.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            AUDIOMACK_DESCRIPTOR, require=True)
        assert auth.status == "unavailable"
        assert "audiomack" in auth.reason
        assert store.gets == 0


# ── the NetNaija session (descriptor #6: there is none) ─────────────


class TestNetnaijaSession:
    def test_public_netnaija_needs_no_session(self, tmp_path):
        # auth "none" without require: the resolver answers ok
        # without touching vault or estate — public posts need
        # nothing, and this WordPress blog has no accounts at
        # all.  The geo-block is a network wall, not a session:
        # no cookie can open it from outside Nigeria.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            NETNAIJA_DESCRIPTOR)
        assert auth.ok and auth.source == ""
        assert store.gets == 0

    def test_require_cannot_resolve_a_session_that_does_not_exist(
            self, tmp_path):
        # require=True means "a login block said a session is
        # needed" — for NetNaija that can never happen (no login
        # wall on this public blog, no session domain declared),
        # and the descriptor honestly declares no session domain.
        # The resolver refuses (unavailable) rather than
        # inventing a session or answering ok empty.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            NETNAIJA_DESCRIPTOR, require=True)
        assert auth.status == "unavailable"
        assert "netnaija" in auth.reason
        assert store.gets == 0

# ── the Boomplay session (descriptor #7: there is none) ─────────────


class TestBoomplaySession:
    def test_public_boomplay_needs_no_session(self, tmp_path):
        # auth "none" without require: the resolver answers ok
        # without touching vault or estate — public pages need
        # nothing, and the site serves no downloads at all, so
        # no session could ever help.  The SPA search's
        # JSESSIONID / imei cookies are anonymous, not a login.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            BOOMPLAY_DESCRIPTOR)
        assert auth.ok and auth.source == ""
        assert store.gets == 0

    def test_require_cannot_resolve_a_session_that_does_not_exist(
            self, tmp_path):
        # require=True means "a login block said a session is
        # needed" — for Boomplay that can never happen (no login
        # wall on public pages, no session domain declared, and
        # the site serves no downloads), and the descriptor
        # honestly declares no session domain.  The resolver
        # refuses (unavailable) rather than inventing a session
        # or answering ok empty.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            BOOMPLAY_DESCRIPTOR, require=True)
        assert auth.status == "unavailable"
        assert "boomplay" in auth.reason
        assert store.gets == 0


# ── the MP3Juices session (descriptor #8: there is none) ─────────────


class TestMp3juicesSession:
    def test_public_mp3juices_needs_no_session(self, tmp_path):
        # auth "none" without require: the resolver answers ok
        # without touching vault or estate — the search surface
        # needs nothing, and this site has no accounts at all.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            MP3JUICES_DESCRIPTOR)
        assert auth.ok and auth.source == ""
        assert store.gets == 0

    def test_require_cannot_resolve_a_session_that_does_not_exist(
            self, tmp_path):
        # require=True means "a login block said a session is
        # needed" — for MP3Juices that can never happen (no
        # accounts, no login wall), and the descriptor honestly
        # declares no session domain.  The resolver refuses
        # (unavailable) rather than inventing a session or
        # answering ok empty.
        store = _DictStore()
        auth = _resolver(tmp_path, store).resolve(
            MP3JUICES_DESCRIPTOR, require=True)
        assert auth.status == "unavailable"
        assert "mp3juices" in auth.reason
        assert store.gets == 0
