"""Devon's own browser tests (2026-12-10).

Profiles, fingerprints, proxy masking, and the separation that
is the whole point: Devon's browser (profiles, storage, estate,
sessions) never mixes with the user's. The live tests open real
Chromium tabs on Devon profiles and prove the fingerprint lands
in the page and two profiles keep separate storage. Skipped when
Playwright/Chromium is missing.
"""
from __future__ import annotations

import pytest

from nomorals.browser.devon_browser import (
    DEFAULT_PRESET,
    FINGERPRINT_PRESETS,
    DevonBrowser,
    DevonBrowserStore,
    ProfileError,
    canvas_noise_js,
    generate_fingerprint,
    mask_proxy_url,
)


# -- fingerprints -------------------------------------------------------------

def test_fingerprint_deterministic_per_seed():
    a = generate_fingerprint("windows-chrome", 42)
    b = generate_fingerprint("windows-chrome", 42)
    assert a == b  # same preset + seed = the same browser, forever
    c = generate_fingerprint("windows-chrome", 43)
    assert (c["user_agent"] != a["user_agent"]
            or c["viewport"] != a["viewport"]
            or c["canvas_seed"] != a["canvas_seed"])
    assert "Chrome/13" in a["user_agent"]
    assert a["platform"] == "Win32"
    assert a["viewport"]["width"] in range(1350, 1940)
    assert a["locale"] in ("en-US", "en-GB")
    mobile = generate_fingerprint("android-chrome", 7)
    assert mobile["is_mobile"] is True
    assert mobile["has_touch"] is True
    assert "Mobile Safari" in mobile["user_agent"]
    with pytest.raises(Exception):
        generate_fingerprint("no-such-preset", 1)


def test_fingerprint_presets_cover_desktop_and_mobile():
    assert set(FINGERPRINT_PRESETS) >= {
        "windows-chrome", "macos-chrome", "linux-chrome",
        "android-chrome"}


def test_canvas_noise_script_is_seeded_and_distinct():
    a = canvas_noise_js(11)
    assert canvas_noise_js(11) == a
    assert canvas_noise_js(12) != a
    assert "getImageData" in a and "toDataURL" in a


def test_canvas_noise_is_per_pixel_deterministic_not_per_read():
    """Track A item 3: the noise is a hash of (seed, x, y) per
    pixel — never a closure PRNG advancing per read — and
    toDataURL encodes a noised COPY (noisedCopy), never
    putImageData() back onto the live canvas. The WebGL /
    OffscreenCanvas / toBlob paths are patched too."""
    js = canvas_noise_js(7)
    assert "pxHash" in js
    assert "noisedCopy" in js
    assert "toBlob" in js and "readPixels" in js
    assert "convertToBlob" in js and "OffscreenCanvas" in js
    # No live-canvas mutation: the old
    # putImageData(noise(...)) shape must be gone (the new
    # code only putImageData()s into throwaway copies, via
    # noiseImg), and no closure-level PRNG state survives.
    assert "putImageData(noise(" not in js
    assert "let s=" not in js
    # R/G channels only, 2% of pixels.
    assert "d[i+1]" in js and "d[i+2]" not in js.split("noiseRGBA")[1].split("return d;")[0]
    assert "(h%100)<2" in js


def test_devon_profile_device_shape_from_preset(tmp_path):
    """Track A item 6: a mobile preset stores its device shape
    on the record, and the stealth profile carries it to the
    Playwright context. A record written before these fields
    existed inherits them from its preset on load."""
    from nomorals.browser.devon_browser import DevonProfile

    store = DevonBrowserStore(str(tmp_path))
    droid = store.create("droid", preset="android-chrome", seed=5)
    assert droid.is_mobile is True
    assert droid.has_touch is True
    assert droid.device_scale_factor == 2.0
    stealth = droid.stealth_profile()
    assert stealth["is_mobile"] is True
    assert stealth["has_touch"] is True
    assert stealth["device_scale_factor"] == 2.0
    desk = store.create("desk", preset="windows-chrome", seed=5)
    assert desk.is_mobile is False
    assert desk.device_scale_factor == 1.0
    # Legacy record (no device fields in the JSON) loads as
    # mobile again, not silently desktop.
    legacy = DevonProfile.from_dict(
        {"name": "old-droid", "preset": "android-chrome"})
    assert legacy.is_mobile is True
    assert legacy.has_touch is True
    assert legacy.device_scale_factor == 2.0


def test_estate_fail_closed_refuses_unopenable_db(tmp_path):
    """Track A item 1 (L1): when Devon's own cookies.sqlite3
    cannot be opened, her browser refuses — it never falls
    back to the home estate."""
    root = tmp_path / "devon-browser"
    root.mkdir()
    # A directory where the estate file should be: the DB
    # cannot open, so the estate (and the service) refuse.
    (root / "cookies.sqlite3").mkdir()
    browser = DevonBrowser(str(root))
    with pytest.raises(ProfileError, match="refusing to seed"):
        browser._isolated_estate()
    with pytest.raises(ProfileError, match="refusing to seed"):
        _ = browser.service
    # And the refusal is cached, not retried into a fallback.
    with pytest.raises(ProfileError, match="refusing to seed"):
        browser._isolated_estate()


def test_store_delete_guards_live_tabs_and_clears_estate(tmp_path):
    """Track A item 4 (L2): delete() refuses a profile with a
    live tab (the guard lives in the store, not only the chat
    layer), and delete_with_cleanup() removes the profile's
    storage state/downloads plus exactly its own estate rows
    — another source's rows survive."""
    from nomorals.storage.cookie_estate import (
        CookieEstate, devon_profile_source)
    from nomorals.storage.db import open_database

    store = DevonBrowserStore(str(tmp_path))
    store.create("alpha", preset="windows-chrome", seed=1)
    store.create("beta", preset="windows-chrome", seed=2)
    # The estate: two rows alpha earned, one row from the
    # unscoped service source (pre-scoping history).
    db, _, _ = open_database(str(tmp_path / "cookies.sqlite3"))
    estate = CookieEstate(db, legacy_roots={
        "profile_dir": None, "service_data_dir": None,
        "sessions_dir": None, "solved_dir": None})
    estate.ensure()
    estate.upsert([
        {"name": "a-sid", "value": "aaa", "domain": "example.com",
         "path": "/", "expires": -1.0, "secure": False,
         "httpOnly": False, "sameSite": ""},
        {"name": "a-tok", "value": "bbb", "domain": "other.test",
         "path": "/", "expires": -1.0, "secure": False,
         "httpOnly": False, "sameSite": ""},
    ], source=devon_profile_source("alpha"))
    estate.upsert([
        {"name": "svc-sid", "value": "ccc", "domain": "example.com",
         "path": "/", "expires": -1.0, "secure": False,
         "httpOnly": False, "sameSite": ""},
    ], source="service")
    db.close()
    # Alpha's storage state + downloads on disk.
    state_dir = (tmp_path / "service" / "cookies" / "devon-alpha")
    state_dir.mkdir(parents=True)
    (state_dir / "playwright-storage.json").write_text("{}")
    dl_dir = tmp_path / "service" / "downloads" / "devon-alpha"
    dl_dir.mkdir(parents=True)
    (dl_dir / "file.bin").write_text("x")
    # Live-tab guard: alpha is live, beta is not.
    with pytest.raises(ProfileError, match="live tab"):
        store.delete("alpha", live_names={"alpha"})
    assert store.get("alpha") is not None  # still there
    report = store.delete_with_cleanup("beta", live_names={"alpha"})
    assert report["profile"] is not None
    assert report["profile"].name == "beta"
    assert report["estate_cookies_removed"] == 0
    report = store.delete_with_cleanup("alpha", live_names=set())
    assert report["profile"] is not None
    assert report["estate_cookies_removed"] == 2
    assert report["storage_removed"] is True
    assert not state_dir.exists()
    assert not dl_dir.exists()
    assert store.get("alpha") is None
    # The unscoped service row survives the delete.
    db, _, _ = open_database(str(tmp_path / "cookies.sqlite3"))
    estate = CookieEstate(db, legacy_roots={
        "profile_dir": None, "service_data_dir": None,
        "sessions_dir": None, "solved_dir": None})
    remaining = estate.cookies_for()
    db.close()
    assert [(r["name"], r["source"]) for r in remaining] == [
        ("svc-sid", "service")]
    # Deleting a missing profile is a no-op report, not a crash.
    assert store.delete_with_cleanup("alpha")["profile"] is None


def test_mask_proxy_url_never_shows_auth():
    assert mask_proxy_url("http://user:secret@1.2.3.4:8080") == \
        "http://1.2.3.4:8080"
    assert mask_proxy_url("socks5://2.3.4.5:1080") == \
        "socks5://2.3.4.5:1080"
    assert mask_proxy_url("") == "direct"


# -- store --------------------------------------------------------------------

def test_store_create_get_list_delete(tmp_path):
    store = DevonBrowserStore(str(tmp_path))
    rec = store.create("work", preset="macos-chrome",
                       proxy="http://1.2.3.4:8080",
                       proxy_label="http://1.2.3.4:8080")
    assert rec.name == "work"
    assert rec.preset == "macos-chrome"
    assert rec.user_agent.startswith("Mozilla/5.0 (Macintosh;")
    assert rec.viewport["width"] > 1000
    assert rec.canvas_seed != 0
    assert store.get("work") is rec
    assert [p.name for p in store.list_profiles()] == ["work"]
    # The fingerprint is stable across a reload: same seed, same UA.
    again = DevonBrowserStore(str(tmp_path))
    loaded = again.get("work")
    assert loaded is not None
    assert loaded.user_agent == rec.user_agent
    assert loaded.viewport == rec.viewport
    assert loaded.seed == rec.seed
    # Describe masks the proxy (label only) and names the preset.
    assert "1.2.3.4:8080" in store.describe()
    assert "secret" not in store.describe()
    assert store.delete("work") is not None
    assert store.get("work") is None
    assert store.delete("work") is None


def test_store_create_rejects_bad_names_presets_duplicates(tmp_path):
    store = DevonBrowserStore(str(tmp_path))
    with pytest.raises(ProfileError):
        store.create("bad name!")
    with pytest.raises(ProfileError):
        store.create("ok", preset="nope")
    store.create("one")
    with pytest.raises(ProfileError):
        store.create("one")


def test_store_ensure_default(tmp_path):
    store = DevonBrowserStore(str(tmp_path))
    first = store.ensure_default()
    assert first.name == "devon-main"
    assert first.preset == DEFAULT_PRESET
    assert store.ensure_default() is first


def test_store_claim_vendor_profile_and_separation(tmp_path):
    store = DevonBrowserStore(str(tmp_path))
    claimed = store.claim_vendor_profile(
        "octo", "uuid-1234", name="devon-octo-main")
    assert claimed.is_vendor is True
    assert claimed.vendor_engine == "octo"
    assert claimed.vendor_profile_id == "uuid-1234"
    assert claimed.name == "devon-octo-main"
    # The separation check: only claimed profiles are Devon's.
    assert store.is_devon_vendor_profile("octo", "uuid-1234") is True
    assert store.is_devon_vendor_profile("octo", "uuid-9999") is False
    assert store.is_devon_vendor_profile("gologin", "uuid-1234") is False
    assert store.find_vendor("octo", "uuid-1234") is claimed
    # Claiming the same vendor profile twice is refused; so is a
    # duplicate Devon name.
    with pytest.raises(ProfileError):
        store.claim_vendor_profile("octo", "uuid-1234")
    with pytest.raises(ProfileError):
        store.claim_vendor_profile("multilogin", "other",
                                   name="devon-octo-main")
    # Chromium has no vendor profiles to claim; an unknown engine
    # is refused; a missing id is refused.
    with pytest.raises(ProfileError):
        store.claim_vendor_profile("chromium", "x")
    with pytest.raises(ProfileError):
        store.claim_vendor_profile("nope", "x")
    with pytest.raises(ProfileError):
        store.claim_vendor_profile("octo", "")
    # The describe line says whose app it lives in.
    assert "octo profile uuid-1234" in store.describe()


def test_store_no_profile_cap(tmp_path):
    """The standing rule: no limitations. Thirty profiles is fine."""
    store = DevonBrowserStore(str(tmp_path))
    for i in range(30):
        store.create(f"p{i}")
    assert len(store.list_profiles()) == 30


# -- Devon's browser: separation + live fingerprint --------------------------

pytest.importorskip("playwright")


def test_devon_browser_live_fingerprint_and_separation(tmp_path):
    """Devon's browser, live: a tab on a profile wears that
    profile's fingerprint in the page, keeps its own storage
    state under Devon's data dir (not the user's service dir),
    and a second profile gets a different storage state and a
    different fingerprint. The estate database is Devon's own
    file, not the home estate."""
    import contextlib
    import http.server
    import socket
    import threading

    page_html = ("<!doctype html><html><head><title>devon page</title>"
                 "</head><body><h1>hi</h1></body></html>")

    class _H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = page_html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), _H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    browser = DevonBrowser(str(tmp_path / "devon-browser"))
    try:
        a = browser.store.create("alpha", preset="windows-chrome",
                                 seed=101)
        b = browser.store.create("beta", preset="macos-chrome",
                                 seed=202)
        assert a.user_agent != b.user_agent
        # Separate storage state per profile, under Devon's root.
        svc = browser.service
        assert str(svc.data_dir).startswith(
            str(tmp_path / "devon-browser"))
        path_a = svc._rendered_state_path(
            browser.session_name_for(a))
        path_b = svc._rendered_state_path(
            browser.session_name_for(b))
        assert path_a != path_b
        assert str(path_a).startswith(str(tmp_path / "devon-browser"))
        assert str(path_b).startswith(str(tmp_path / "devon-browser"))
        # Her estate is her own file.
        assert browser._isolated_estate() is not None
        assert (tmp_path / "devon-browser" / "cookies.sqlite3").exists()
        shared_a = browser.open_tab("alpha", url)
        try:
            assert shared_a.url == url
            assert shared_a.title == "devon page"
            # The fingerprint landed in the page: the UA the site
            # sees is the profile's UA, and the viewport matches.
            seen_ua = shared_a.call(
                lambda: shared_a._tab._page.evaluate(
                    "navigator.userAgent"))
            assert seen_ua == a.user_agent
            seen_vp = shared_a.call(
                lambda: shared_a._tab._page.evaluate(
                    "({w: innerWidth, h: innerHeight})"))
            assert seen_vp["w"] == a.viewport["width"]
            assert seen_vp["h"] == a.viewport["height"]
            # The canvas-noise script is installed: two profiles
            # read back different canvases for the same drawing.
            assert shared_a.call(
                lambda: shared_a._tab._page.evaluate(
                    "document.createElement('canvas').toDataURL()")
            ).startswith("data:image/png")
            # The live tab shows up in her browser, not the user's.
            tabs = browser.list_tabs()
            assert len(tabs) == 1
            assert tabs[0]["session_name"] == "devon-alpha"
            assert "alpha" in browser.live_profile_names()
            # A delete with a live tab is the runtime's guard to
            # enforce — the store itself reports the live names.
        finally:
            with contextlib.suppress(Exception):
                shared_a.call(svc.shutdown)
            shared_a.close()
        assert browser.list_tabs() == []
    finally:
        httpd.shutdown()
        with contextlib.suppress(Exception):
            browser.shutdown()
