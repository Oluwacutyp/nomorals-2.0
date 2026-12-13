"""Devon's browser, pattern round (2026-12-13): P1/P2/P3/P4/P5/P6/P7/P8/P10.

Tests for the mined-pattern build on ``feat/devon-browser-patterns``:

- P1 noise stability, incl. the T1 regression (two reads of one
  canvas must hash identically; solid fills untouched).
- P2 audit mismatch detection (pure rules + live run at launch).
- P3/P4 spoof overrides (labelled approximations, off by default).
- P5 humanized input (Bezier/digraph, ``isTrusted`` live).
- P6/P7 fail-closed proxy (proof before attach, alignment,
  cut-on-drop, no password in CLI args).
- P8 guarded CDP (200 / 409 PROFILE_BUSY / 401 / 403).
- P10 coherent device presets.
- Boot check: "Devon: ready" in an isolated NM_HOME.

Live tests open real Chromium and are skipped when
Playwright/Chromium is missing.
"""

from __future__ import annotations

import contextlib
import http.server
import os
import random
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from nomorals.browser.device_presets import (
    FINGERPRINT_PRESETS,
    check_preset_coherence,
)
from nomorals.browser.devon_browser import (
    DevonBrowser,
    DevonBrowserStore,
    ProfileError,
    canvas_noise_js,
    generate_fingerprint,
)
from nomorals.browser.fingerprint_audit import (
    AuditResult,
    audit_fingerprint,
    run_audit,
)
from nomorals.browser.guarded_cdp import (
    OWNER_NAMESPACE_DEVON,
    OWNER_NAMESPACE_USER,
    GuardedCDP,
    GuardedCDPClient,
    GuardError,
)
from nomorals.browser.humanize import (
    Humanizer,
    bezier_path,
    digraph_delay,
    fitts_duration,
    resolve_input_mode,
)
from nomorals.browser.proxy_guard import (
    ProxyDropWatcher,
    ProxyProofError,
    align_from_country,
    prove_proxy,
    webrtc_block_js,
    webrtc_launch_args,
)
from nomorals.browser.spoof_overrides import (
    audio_shim_js,
    platform_override_js,
    spoof_scripts,
    webgl_override_js,
)

#: Canvas probe page (same drawing as the audit probe: gradient
#: + solid green + solid white blocks).
PROBE_HTML = """<!doctype html><html><body>
<canvas id="c" width="200" height="100"></canvas>
<script>
const ctx = document.getElementById('c').getContext('2d');
const g = ctx.createLinearGradient(0,0,200,0);
g.addColorStop(0,'#ff0000'); g.addColorStop(1,'#0000ff');
ctx.fillStyle = g; ctx.fillRect(0,0,200,50);
ctx.fillStyle = '#00ff00'; ctx.fillRect(0,50,100,50);
ctx.fillStyle = '#ffffff'; ctx.fillRect(100,50,100,50);
window.__probe = function(){
  const img = ctx.getImageData(0,0,200,100).data;
  let h = 0; for (let i=0;i<img.length;i++){ h = (Math.imul(h,31) + img[i])|0; }
  let solidChanged = 0;
  const s = ctx.getImageData(0,50,100,50).data;
  for (let i=0;i<s.length;i+=4){ if(!(s[i]===0&&s[i+1]===255&&s[i+2]===0&&s[i+3]===255)) solidChanged++; }
  return {hash: h, solidChanged: solidChanged};
};
window.__url = function(){ return document.getElementById('c').toDataURL(); };
</script></body></html>"""

#: A fabricated "live" fingerprint: Windows UA, everything agreeing.
CLEAN_OBSERVED = {
    "ua": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/132.0.0.0 Safari/537.36"
    ),
    "platform": "Win32",
    "chUaPlatform": "Windows",
    "lang": "en-US",
    "langs": ["en-US"],
    "tz": "America/New_York",
    "tzOffset": 300,
    "webdriver": False,
    "hw": 16,
    "mem": 8,
    "webglVendor": "Google Inc. (NVIDIA)",
    "webglRenderer": (
        "ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x0000286B) Direct3D11 vs_5_0 ps_5_0, D3D11)"
    ),
    "plugins": 5,
    "fonts": [True, True, True, True, True],
    "canvasHash1": 123,
    "canvasHash2": 123,
    "solidChanged": 0,
}

CLEAN_EXPECTED = {
    "platform": "Win32",
    "locale": "en-US",
    "timezone_id": "America/New_York",
    "webgl_vendor": "Google Inc. (NVIDIA)",
    "webgl_renderer": (
        "ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x0000286B) Direct3D11 vs_5_0 ps_5_0, D3D11)"
    ),
    "hardware_concurrency": 16,
    "device_memory": 8,
}


def _mismatch_names(result: AuditResult) -> set[str]:
    return {m.name for m in result.mismatches}


def _serve_probe():
    """Serve PROBE_HTML on a loopback port (init scripts only
    run on real navigation — ``set_content`` skips them in
    this Playwright version). Returns ``(url, httpd)``."""
    import http.server

    class _H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = PROBE_HTML.encode()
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
    return f"http://127.0.0.1:{port}/", httpd


# -- P1: deterministic edge-aware canvas noise -------------------------------


def test_noise_script_deterministic_per_seed():
    a = canvas_noise_js(11)
    assert canvas_noise_js(11) == a
    assert canvas_noise_js(12) != a
    assert "getImageData" in a and "toDataURL" in a
    # Pure function of (seed, x, y): no running PRNG state.
    assert "h32" in a
    assert "mulberry" not in a.lower()
    # toDataURL noises a COPY, never the live canvas.
    assert "createElement('canvas')" in a
    assert "putImageData(noise" in a


pytest.importorskip("playwright")


def test_noise_live_stable_same_page_reload_and_solid_fill():
    """The T1 regression, live: two reads of one canvas hash
    identically, across reload too; a different seed differs;
    solid fills are untouched; toDataURL does not mutate the
    live canvas."""
    from playwright.sync_api import sync_playwright

    url, httpd = _serve_probe()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                pg = browser.new_page()
                pg.add_init_script(canvas_noise_js(12345))
                pg.goto(url)
                pg.wait_for_timeout(200)
                r1 = pg.evaluate("window.__probe()")
                r2 = pg.evaluate("window.__probe()")
                assert r1["hash"] == r2["hash"], "T1 regression: same-page reads differ"
                assert r1["solidChanged"] == 0, "noise touched a solid fill"
                u1 = pg.evaluate("window.__url()")
                # toDataURL must not mutate the live canvas: the
                # solid block still reads back pure green after it.
                after = pg.evaluate("window.__probe()")
                assert after["solidChanged"] == 0
                assert after["hash"] == r1["hash"]
                pg.reload()
                pg.wait_for_timeout(200)
                r3 = pg.evaluate("window.__probe()")
                assert r3["hash"] == r1["hash"], "noise is not stable across reload"
                assert pg.evaluate("window.__url()") == u1
                pg.close()
                pg2 = browser.new_page()
                pg2.add_init_script(canvas_noise_js(999))
                pg2.goto(url)
                pg2.wait_for_timeout(200)
                r4 = pg2.evaluate("window.__probe()")
                assert r4["hash"] != r1["hash"], "different seed must read back differently"
                assert r4["solidChanged"] == 0
                pg2.close()
            finally:
                browser.close()
    finally:
        httpd.shutdown()


# -- P2: fingerprint consistency audit ---------------------------------------


def test_audit_clean_profile_has_no_mismatches():
    result = audit_fingerprint(dict(CLEAN_OBSERVED), dict(CLEAN_EXPECTED))
    assert result.mismatches == []
    assert any("fonts_unpinned" in r for r in result.residuals)


def test_audit_names_each_mismatch_individually():
    # T4 leaks: Linux platform under a Windows UA, webdriver true,
    # SwiftShader renderer.
    observed = dict(CLEAN_OBSERVED)
    observed["platform"] = "Linux x86_64"
    observed["webdriver"] = True
    observed["webglRenderer"] = (
        "ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) "
        "(0x0000C0DE)), SwiftShader driver)"
    )
    result = audit_fingerprint(observed, dict(CLEAN_EXPECTED))
    names = _mismatch_names(result)
    assert "platform" in names
    assert "ua_platform" in names
    assert "webdriver" in names
    assert "webgl_renderer" in names
    assert "webgl_software_renderer" in names
    # Each mismatch names what was expected vs what was seen.
    by_name = {m.name: m for m in result.mismatches}
    assert by_name["platform"].expected == "Win32"
    assert by_name["platform"].observed == "Linux x86_64"


def test_audit_timezone_locale_chua_hardware_and_canvas():
    observed = dict(CLEAN_OBSERVED)
    observed["tz"] = "UTC"
    observed["lang"] = "de-DE"
    observed["chUaPlatform"] = "Linux x86_64"
    observed["hw"] = 4
    observed["mem"] = 2
    observed["canvasHash2"] = 999
    observed["solidChanged"] = 74
    result = audit_fingerprint(observed, dict(CLEAN_EXPECTED))
    names = _mismatch_names(result)
    assert {
        "timezone",
        "locale",
        "ch_ua_platform",
        "hardware_concurrency",
        "device_memory",
        "canvas_stability",
        "canvas_solid_fill",
    } <= names


def test_audit_records_spoof_residuals_not_mismatches():
    expected = dict(CLEAN_EXPECTED)
    expected.update({"spoof_platform": True, "spoof_webgl": True, "spoof_audio": True})
    result = audit_fingerprint(dict(CLEAN_OBSERVED), expected)
    assert result.mismatches == []
    joined = " ".join(result.residuals)
    assert "platform_approximation" in joined
    assert "webgl_approximation" in joined
    assert "audio_approximation" in joined


def test_run_audit_with_fake_page_and_failed_probe():
    class FakePage:
        def __init__(self, result):
            self._result = result

        def evaluate(self, _js):
            return self._result

    result = run_audit(FakePage(dict(CLEAN_OBSERVED)), dict(CLEAN_EXPECTED))
    assert result.mismatches == []

    class BrokenPage:
        def evaluate(self, _js):
            raise RuntimeError("boom")

    failed = run_audit(BrokenPage(), dict(CLEAN_EXPECTED))
    assert "probe_failed" in _mismatch_names(failed)


# -- P3/P4: spoof overrides ---------------------------------------------------


def test_spoof_scripts_off_by_default_and_labelled():
    assert spoof_scripts() == []
    scripts = spoof_scripts(
        platform="Win32",
        spoof_platform=True,
        webgl_vendor="Google Inc. (NVIDIA)",
        webgl_renderer="ANGLE (NVIDIA, X)",
        spoof_webgl=True,
        audio_seed=7,
        spoof_audio=True,
    )
    assert len(scripts) == 3
    assert all("CDP-layer approximation" in s for s in scripts)
    assert "Win32" in scripts[0]
    assert "NVIDIA" in scripts[1]
    assert "AudioBuffer" in scripts[2]


def test_spoof_platform_and_webgl_scripts_land_live():
    """The overrides change what the page reports (and the
    audit can still see they are approximations)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            pg = browser.new_page()
            pg.add_init_script(platform_override_js("Win32"))
            pg.add_init_script(
                webgl_override_js("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, Fake RTX)")
            )
            pg.add_init_script(audio_shim_js(7))
            pg.goto("data:text/html,<html><body>hi</body></html>")
            assert pg.evaluate("navigator.platform") == "Win32"
            seen = pg.evaluate(
                "(() => { const gl = document.createElement('canvas')"
                ".getContext('webgl'); const d = gl.getExtension("
                "'WEBGL_debug_renderer_info'); return "
                "gl.getParameter(d.UNMASKED_RENDERER_WEBGL); })()"
            )
            assert seen == "ANGLE (NVIDIA, Fake RTX)"
            pg.close()
        finally:
            browser.close()


# -- P5: humanized input ------------------------------------------------------


def test_bezier_path_endpoints_and_shape():
    pts = bezier_path((0, 0), (10, 30), (30, -10), (40, 20), n=10)
    assert len(pts) == 11
    assert pts[0] == (0, 0)
    assert pts[-1] == (40, 20)
    # The path bends off the straight line (control points
    # matter): some point deviates from y = 0.5x by > 1px.
    assert any(abs(y - 0.5 * x) > 1 for x, y in pts[1:-1])


def test_fitts_duration_far_and_small_take_longer():
    near = fitts_duration(50, 40)
    far = fitts_duration(800, 40)
    small = fitts_duration(800, 5)
    assert far > near
    assert small > far


def test_digraph_delay_fast_pairs_and_spaces():
    rng = random.Random(1)
    fast = [digraph_delay("t", "h", rng) for _ in range(20)]
    assert all(0.03 <= d <= 0.07 for d in fast)
    slow = [digraph_delay("q", "z", rng) for _ in range(20)]
    assert all(0.07 <= d <= 0.16 for d in slow)
    assert digraph_delay("o", " ", rng) >= 0.12


def test_resolve_input_mode_auto_fast_human():
    assert resolve_input_mode("auto", "https://example.com/") == "fast"
    assert resolve_input_mode("auto", "https://example.com/login") == "human"
    assert resolve_input_mode("auto", "https://www.instagram.com/x") == "human"
    assert resolve_input_mode("auto", "https://shop.example/checkout") == "human"
    assert resolve_input_mode("fast", "https://example.com/login") == "fast"
    assert resolve_input_mode("human", "https://example.com/") == "human"
    assert resolve_input_mode("bogus", "https://example.com/") == "fast"


def test_humanizer_live_istrusted_mouse_keys_click_scroll():
    """T2, live: Bezier mouse + digraph typing + inertial wheel
    through CDP — every event isTrusted, text lands."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            pg = browser.new_page()
            pg.set_content(
                '<input id="t" style="position:absolute;left:100px;'
                'top:100px;width:300px">'
                '<button id="b" style="position:absolute;left:400px;'
                'top:200px">go</button>'
                '<div id="log" style="height:2000px"></div><script>'
                'document.addEventListener("mousemove",e=>{'
                "window.__mx=(window.__mx||0)+1;"
                "window.__lastTrusted=e.isTrusted;});"
                'document.addEventListener("wheel",e=>{'
                "window.__wh=(window.__wh||0)+1;"
                "window.__whTrusted=e.isTrusted;});"
                'document.getElementById("t").addEventListener'
                '("keydown",e=>{window.__kd=(window.__kd||0)+1;'
                "window.__kdTrusted=e.isTrusted;});"
                'document.getElementById("b").addEventListener'
                '("click",e=>{window.__clicked=e.isTrusted;});'
                "</script>"
            )
            human = Humanizer(pg, rng=random.Random(3))
            human.move_to(420, 210)
            assert pg.evaluate("window.__mx") >= 8
            assert pg.evaluate("window.__lastTrusted") is True
            human.click(420, 210)
            assert pg.evaluate("window.__clicked") is True
            pg.click("#t")
            delays = human.type_text("hello world")
            assert len(delays) == 11
            assert pg.evaluate("document.getElementById('t').value") == "hello world"
            assert pg.evaluate("window.__kd") == 11
            assert pg.evaluate("window.__kdTrusted") is True
            steps = human.scroll(300)
            assert len(steps) >= 2  # inertial decay, not one jump
            assert pg.evaluate("window.__wh") >= 2
            assert pg.evaluate("window.__whTrusted") is True
            pg.close()
        finally:
            browser.close()


# -- P6/P7: fail-closed proxy --------------------------------------------------


def test_prove_proxy_with_fake_resolver():
    def ok(_url, _timeout):
        return {"status": "success", "query": "1.2.3.4", "countryCode": "US", "city": "New York"}

    proof = prove_proxy("http://1.2.3.4:8080", resolver=ok)
    assert proof.exit_ip == "1.2.3.4"
    assert proof.country == "US"

    def dead(_url, _timeout):
        raise ConnectionError("refused")

    with pytest.raises(ProxyProofError):
        prove_proxy("http://127.0.0.1:9", resolver=dead)

    def no_ip(_url, _timeout):
        return {"status": "success"}

    with pytest.raises(ProxyProofError):
        prove_proxy("http://1.2.3.4:8080", resolver=no_ip)


def test_align_from_country_keeps_preset_when_unresolved():
    aligned = align_from_country("US", preset_timezone="Africa/Lagos", preset_locale="en-GB")
    assert aligned["aligned"] is True
    assert aligned["timezone_id"] == "America/New_York"
    assert aligned["locale"] == "en-US"
    assert aligned["geolocation"]["latitude"] == 39.0
    kept = align_from_country("", preset_timezone="Africa/Lagos", preset_locale="en-GB")
    assert kept["aligned"] is False
    assert kept["timezone_id"] == "Africa/Lagos"
    assert kept["locale"] == "en-GB"
    assert "never guessing" in kept["note"]


def test_webrtc_launch_args_and_block_script():
    flag = "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"
    assert webrtc_launch_args("block", has_proxy=True) == [flag]
    assert webrtc_launch_args("block", has_proxy=False) == [flag]
    assert webrtc_launch_args("tcp_only", has_proxy=False) == [flag]
    assert webrtc_launch_args("auto", has_proxy=True) == [flag]
    assert webrtc_launch_args("auto", has_proxy=False) == []
    with pytest.raises(ValueError):
        webrtc_launch_args("nope", has_proxy=True)
    assert "RTCPeerConnection" in webrtc_block_js()


def test_proxy_drop_watcher_fires_once_on_drop():
    calls = []
    state = {"n": 0}

    def flaky(_url, _timeout):
        state["n"] += 1
        if state["n"] >= 2:
            raise ConnectionError("proxy died")
        return {"status": "success", "query": "1.2.3.4", "countryCode": "US"}

    watcher = ProxyDropWatcher(
        "http://1.2.3.4:8080", on_drop=calls.append, interval_s=0.05, resolver=flaky
    )
    watcher.start()
    deadline = time.time() + 5
    while not calls and time.time() < deadline:
        time.sleep(0.05)
    watcher.stop()
    assert len(calls) == 1
    assert isinstance(calls[0], ProxyProofError)


def test_open_tab_fail_closed_dead_proxy(tmp_path):
    """A proxy that fails its proof never launches a tab: the
    service is never touched, and nothing browses direct."""
    touched = []

    class FakeService:
        def open_rendered_tab(self, *args, **kwargs):
            touched.append((args, kwargs))
            raise AssertionError("must not launch on a dead proxy")

    browser = DevonBrowser(str(tmp_path / "devon-browser"), service=FakeService())
    browser.store.create("dead", proxy="http://127.0.0.1:9", proxy_watch_interval_s=0)

    def dead_resolver(_url, _timeout):
        raise ConnectionError("connection refused")

    with pytest.raises(ProfileError, match="fail closed"):
        browser.open_tab("dead", "http://example.com", resolver=dead_resolver)
    assert touched == []
    assert browser._held_slots == {}


def test_open_tab_guard_409_names_holder(tmp_path):
    """A second driver for the same profile gets 409 with the
    holder named — before any launch is attempted."""
    guard = GuardedCDP(token="tok-1").start()
    try:
        client = GuardedCDPClient(guard.base_url, "tok-1")
        client.acquire(OWNER_NAMESPACE_DEVON, "busy", "someone-else")

        class FakeService:
            def open_rendered_tab(self, *args, **kwargs):
                raise AssertionError("must not launch while busy")

        browser = DevonBrowser(str(tmp_path / "devon-browser"), service=FakeService(), guard=guard)
        browser.store.create("busy", proxy_watch_interval_s=0)
        with pytest.raises(ProfileError, match="someone-else"):
            browser.open_tab("busy", "http://example.com")
    finally:
        guard.stop()


def test_no_proxy_password_in_chromium_args():
    """Proxy auth travels in Playwright's launch dict, never in
    argv: there is no --proxy-server flag anywhere in the
    launch args, and the parsed config keeps the password out
    of the server string."""
    from nomorals.browser.service import (
        _LOW_RESOURCE_CHROME_ARGS,
        _STEALTH_CHROME_ARGS,
        _playwright_proxy_config,
    )

    for arg in list(_LOW_RESOURCE_CHROME_ARGS) + list(_STEALTH_CHROME_ARGS):
        assert "--proxy-server" not in arg
        assert "secret" not in arg
    cfg = _playwright_proxy_config("http://user:secret@1.2.3.4:8080")
    assert cfg["server"] == "http://1.2.3.4:8080"
    assert "secret" not in cfg["server"]
    assert cfg["username"] == "user"
    assert cfg["password"] == "secret"


# -- P8: guarded CDP -----------------------------------------------------------


def test_guarded_cdp_acquire_busy_unauthorized_release():
    guard = GuardedCDP(token="tok-1").start()
    try:
        assert guard.base_url.startswith("http://127.0.0.1:")
        alice = GuardedCDPClient(guard.base_url, "tok-1")
        bob = GuardedCDPClient(guard.base_url, "tok-1")
        assert alice.acquire(OWNER_NAMESPACE_DEVON, "main", "alice")["owner"] == "alice"
        # Second acquire while busy: 409 with the owner named.
        with pytest.raises(GuardError) as excinfo:
            bob.acquire(OWNER_NAMESPACE_DEVON, "main", "bob")
        assert excinfo.value.status == 409
        assert excinfo.value.owner == "alice"
        # No token: 401.
        req = urllib.request.Request(
            guard.base_url + "/acquire",
            method="POST",
            data=b'{"namespace":"devon","profile":"x","owner":"mallory"}',
        )
        with pytest.raises(urllib.error.HTTPError) as herr:
            urllib.request.urlopen(req, timeout=3)
        assert herr.value.code == 401
        # Wrong token: 401.
        wrong = GuardedCDPClient(guard.base_url, "nope")
        with pytest.raises(GuardError) as excinfo:
            wrong.acquire(OWNER_NAMESPACE_DEVON, "main", "mallory")
        assert excinfo.value.status == 401
        # Release by a non-owner: 403.
        with pytest.raises(GuardError) as excinfo:
            bob.release(OWNER_NAMESPACE_DEVON, "main", "bob")
        assert excinfo.value.status == 403
        # Release by the owner, then re-acquire works.
        assert alice.release(OWNER_NAMESPACE_DEVON, "main", "alice")["released"] is True
        assert bob.acquire(OWNER_NAMESPACE_DEVON, "main", "bob")["owner"] == "bob"
        # Namespaces never share a slot: the user's "main" is a
        # different lock from Devon's "main".
        assert alice.acquire(OWNER_NAMESPACE_USER, "main", "alice")["owner"] == "alice"
    finally:
        guard.stop()


# -- P10: coherent device presets ----------------------------------------------


def test_all_presets_coherent_and_new_devices_present():
    assert set(FINGERPRINT_PRESETS) >= {
        "windows-chrome",
        "macos-chrome",
        "linux-chrome",
        "android-chrome",
        "windows-nvidia",
        "windows-intel",
        "macos-apple",
        "linux-mesa",
        "android-pixel",
    }
    for name, preset in FINGERPRINT_PRESETS.items():
        problems = check_preset_coherence(preset)
        assert problems == [], f"{name}: {problems}"
    nvidia = FINGERPRINT_PRESETS["windows-nvidia"]
    assert "NVIDIA" in (nvidia.webgl_renderer or "")
    assert nvidia.hardware_concurrency == 16
    apple = FINGERPRINT_PRESETS["macos-apple"]
    assert "Apple" in (apple.webgl_renderer or "")
    android = FINGERPRINT_PRESETS["android-pixel"]
    assert android.is_mobile is True
    assert "Adreno" in (android.webgl_renderer or "")


def test_generate_fingerprint_carries_device_claims():
    fp = generate_fingerprint("windows-nvidia", 7)
    assert fp["webgl_vendor"] == "Google Inc. (NVIDIA)"
    assert "RTX 4070" in (fp["webgl_renderer"] or "")
    assert fp["hardware_concurrency"] == 16
    assert fp["device_memory"] == 8
    plain = generate_fingerprint("windows-chrome", 7)
    assert plain["webgl_renderer"] is None


def test_store_create_validates_new_options(tmp_path):
    store = DevonBrowserStore(str(tmp_path))
    with pytest.raises(ProfileError):
        store.create("bad-mode", input_mode="weird")
    with pytest.raises(ProfileError):
        store.create("bad-webrtc", webrtc_policy="wide-open")
    rec = store.create(
        "opt",
        preset="windows-nvidia",
        input_mode="human",
        webrtc_policy="block",
        spoof_platform=True,
        spoof_webgl=True,
    )
    assert rec.input_mode == "human"
    assert rec.webrtc_policy == "block"
    assert rec.spoof_platform is True
    assert rec.spoof_webgl is True
    # Round-trip through the store keeps the options.
    again = DevonBrowserStore(str(tmp_path)).get("opt")
    assert again is not None
    assert again.input_mode == "human"
    assert again.webrtc_policy == "block"
    assert again.input_mode_for("https://example.com/login") == "human"


# -- live launch: audit at launch + fail-closed wiring --------------------------


def test_devon_browser_live_launch_audit_and_noise(tmp_path):
    """A real tab on a Devon profile: the launch audit runs,
    the platform spoof lands (no 'platform' mismatch), the
    canvas noise is stable (no T1 mismatch), and the audit
    still reports its known residuals."""
    page_html = (
        "<!doctype html><html><head><title>devon page</title></head><body><h1>hi</h1></body></html>"
    )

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
        browser.store.create(
            "alpha",
            preset="windows-chrome",
            seed=101,
            spoof_platform=True,
            proxy_watch_interval_s=0,
        )
        shared = browser.open_tab("alpha", url)
        try:
            result = browser.last_audit("alpha")
            assert result is not None
            names = _mismatch_names(result)
            assert "platform" not in names
            assert "webdriver" not in names
            assert "canvas_stability" not in names
            assert "canvas_solid_fill" not in names
            assert any("fonts_unpinned" in r for r in result.residuals)
            assert any("platform_approximation" in r for r in result.residuals)
            assert shared.url == url
        finally:
            browser.close_tab(shared, "alpha")
        # The slot is free again after close.
        assert browser._held_slots == {}
    finally:
        httpd.shutdown()
        with contextlib.suppress(Exception):
            browser.shutdown()


# -- boot check ------------------------------------------------------------------


def test_boot_devon_ready_in_isolated_home(tmp_path):
    """Boot check: in an isolated NM_HOME, the browser package
    imports, DevonBrowser constructs, the default profile is
    created, and the process prints "Devon: ready"."""
    repo_root = Path(__file__).resolve().parents[1]
    home = tmp_path / "home"
    home.mkdir()
    code = (
        "import os\n"
        "from nomorals.browser.devon_browser import DevonBrowser\n"
        "b = DevonBrowser(os.path.join(os.environ['NM_HOME'], "
        "'devon-browser'))\n"
        "b.store.ensure_default()\n"
        "print('Devon: ready')\n"
    )
    env = dict(os.environ)
    env["NM_HOME"] = str(home)
    env["PYTHONPATH"] = str(repo_root)
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        cwd=str(repo_root),
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "Devon: ready" in proc.stdout
