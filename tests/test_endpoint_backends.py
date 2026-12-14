"""Tests for nomorals.core.endpoint_backends — environmental routing.

The routing decision is driven by what *this system* can do (capability
probe per system), not by whether native could do it in theory:

* full system (all native prerequisites present) -> native wins;
* bare system (phone profile / missing GPU, models, binaries) -> the
  same call falls back to the external endpoint and still delivers;
* both paths stay reachable: mode=native / mode=external override the
  probe in either direction;
* unkeyed external + missing native -> honest "unavailable" naming both
  sides, never a fake result.
"""

from __future__ import annotations

import base64
import io
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nomorals.core import endpoint_backends as eb

FULL = {
    "local_llm": True, "torch": True, "diffusers": True, "image_model": True,
    "pillow": True, "ffmpeg": True, "rembg": True, "edge_tts": True,
    "faster_whisper": True, "tesseract": True,
}
BARE = {key: False for key in FULL}
PHONE = dict(BARE, profile_kind="termux")


def full_probe(**over):
    flags = dict(FULL, **over)
    profile = flags.pop("profile_kind", "laptop")
    return eb.probe_system(overrides={**flags, "profile_kind": profile})


def bare_probe(**over):
    flags = dict(BARE, **over)
    profile = flags.pop("profile_kind", "termux")
    return eb.probe_system(overrides={**flags, "profile_kind": profile})


@pytest.fixture(autouse=True)
def _no_vault(monkeypatch):
    monkeypatch.setenv("NM_BACKENDS_USE_VAULT", "0")
    eb._clear_key_cache()
    yield
    eb._clear_key_cache()


@pytest.fixture
def keyed(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("POLLINATIONS_API_KEY", "sk-test-pollinations")
    monkeypatch.setenv("REMOVE_BG_API_KEY", "sk-test-removebg")
    yield


@pytest.fixture
def unkeyed(monkeypatch):
    for name in ("OPENAI_API_KEY", "NM_OPENAI_API_KEY", "POLLINATIONS_API_KEY",
                 "NM_POLLINATIONS_API_KEY", "REMOVE_BG_API_KEY", "NM_REMOVE_BG_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    yield


# ---------------------------------------------------------------------------
# decide(): the probe drives the path
# ---------------------------------------------------------------------------

def test_decide_full_system_goes_native(keyed):
    probe = full_probe()
    for cap in eb.CAPABILITIES:
        d = eb.decide(cap, probe=probe)
        if cap in eb.BROWSER_ONLY_CAPABILITIES:
            # No API route exists for these on any machine: even a full
            # system routes them to the browser rung, never to a fake API.
            assert d.path == "browser", (cap, d)
            assert d.provider.startswith("browser/"), (cap, d)
            continue
        assert d.path == "native", (cap, d)
        assert d.profile_kind == "laptop"
        assert "native on this system" in d.reason


def test_decide_bare_system_falls_back_to_external(keyed):
    probe = bare_probe()
    for cap in eb.CAPABILITIES:
        d = eb.decide(cap, probe=probe)
        if cap in eb.BROWSER_ONLY_CAPABILITIES:
            # No external endpoint exists for these either: the browser
            # rung is the fallback, not a keyed endpoint.
            assert d.path == "browser", (cap, d)
            continue
        assert d.path == "external", (cap, d)
        assert d.missing, cap  # the reason names what the system lacks
        assert "native unavailable on this system" in d.reason


def test_decide_phone_profile_goes_external_even_for_light_rungs(keyed):
    # A phone where Pillow/ffmpeg happen to exist still cannot run the
    # heavy native rungs — the profile itself is part of the decision.
    probe = eb.probe_system(overrides={**FULL, "profile_kind": "termux"})
    for cap in (eb.Capability.IMAGE_GEN, eb.Capability.VIDEO_GEN, eb.Capability.REMOVEBG):
        assert eb.decide(cap, probe=probe).path == "external"


def test_decide_bare_unkeyed_is_honestly_unavailable(unkeyed):
    probe = bare_probe()
    for cap in eb.CAPABILITIES:
        d = eb.decide(cap, probe=probe)
        if cap in eb.BROWSER_ONLY_CAPABILITIES:
            # The browser rung needs no API key: it still routes, even
            # unkeyed on a bare system.
            assert d.path == "browser", (cap, d)
            assert not d.external_key_missing, cap
            continue
        assert d.path == "unavailable", (cap, d)
        assert d.external_key_missing, cap
        assert d.missing, cap
        assert "not set" in d.reason


def test_decide_partial_system_is_per_capability(keyed):
    # Only image editing is natively possible: chat goes external, edit native.
    probe = eb.probe_system(overrides={**BARE, "pillow": True, "profile_kind": "laptop"})
    assert eb.decide(eb.Capability.CHAT, probe=probe).path == "external"
    assert eb.decide(eb.Capability.IMAGE_EDIT, probe=probe).path == "native"
    assert eb.decide(eb.Capability.IMAGE_GEN, probe=probe).path == "external"


def test_decide_unknown_capability():
    with pytest.raises(ValueError):
        eb.decide("teleport")


# ---------------------------------------------------------------------------
# call(): both directions, with injected implementations
# ---------------------------------------------------------------------------

def test_call_full_system_uses_native_even_when_external_keyed(keyed):
    calls: list[str] = []

    def native_fn(*args, **kwargs):
        calls.append("native")
        return "native-result"

    def external_fn(*args, **kwargs):
        calls.append("external")
        return "external-result"

    result, receipt = eb.call(
        eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
        probe=full_probe(), native_fn=native_fn, external_fn=external_fn)
    assert result == "native-result"
    assert calls == ["native"]  # external never even attempted
    assert receipt.path == "native"
    assert receipt.provider == "local-llm"
    assert receipt.mode == "auto"
    assert receipt.profile_kind == "laptop"


def test_call_bare_system_falls_back_and_still_delivers(keyed):
    calls: list[str] = []

    def native_fn(*args, **kwargs):
        calls.append("native")
        return "native-result"

    def external_fn(*args, **kwargs):
        calls.append("external")
        return "external-result"

    result, receipt = eb.call(
        eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
        probe=bare_probe(), native_fn=native_fn, external_fn=external_fn)
    assert result == "external-result"
    assert calls == ["external"]
    assert receipt.path == "external"
    assert receipt.provider == "openai"
    assert receipt.missing  # receipt says what the system lacks
    assert "no on-box LLM server" in receipt.reason


def test_call_mode_external_reaches_endpoint_on_full_system(keyed):
    calls: list[str] = []

    def native_fn(*args, **kwargs):
        calls.append("native")
        return "native-result"

    def external_fn(*args, **kwargs):
        calls.append("external")
        return "external-result"

    _, receipt = eb.call(
        eb.Capability.IMAGE_GEN, "a red cat",
        mode="external", probe=full_probe(),
        native_fn=native_fn, external_fn=external_fn)
    assert calls == ["external"]
    assert receipt.path == "external"
    assert "explicit mode=external" in receipt.reason


def test_call_mode_native_honoured_on_bare_system_and_fails_honestly(keyed):
    def native_fn(*args, **kwargs):
        raise eb.NativeUnavailable("no on-box LLM server reachable")

    with pytest.raises(eb.NativeUnavailable):
        eb.call(eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
                mode="native", probe=bare_probe(), native_fn=native_fn,
                external_fn=lambda *a, **k: "external-result")


def test_call_env_mode_override(keyed, monkeypatch):
    monkeypatch.setenv("NM_BACKENDS_CHAT_MODE", "external")
    calls: list[str] = []

    def native_fn(*args, **kwargs):
        calls.append("native")
        return "native-result"

    def external_fn(*args, **kwargs):
        calls.append("external")
        return "external-result"

    _, receipt = eb.call(eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
                         probe=full_probe(), native_fn=native_fn, external_fn=external_fn)
    assert calls == ["external"]
    assert receipt.mode == "external"


def test_call_bare_unkeyed_raises_naming_both_sides(unkeyed):
    with pytest.raises(eb.BackendUnavailable) as excinfo:
        eb.call(eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
                probe=bare_probe())
    assert "OPENAI_API_KEY" in str(excinfo.value)
    assert "no on-box LLM server" in str(excinfo.value)
    assert excinfo.value.receipt is not None
    assert excinfo.value.receipt.path == "unavailable"


def test_call_chosen_path_failure_carries_receipt(keyed):
    def external_fn(*args, **kwargs):
        raise RuntimeError("boom")

    with pytest.raises(eb.BackendCallError) as excinfo:
        eb.call(eb.Capability.CHAT, [{"role": "user", "content": "hi"}],
                probe=bare_probe(), external_fn=external_fn)
    assert excinfo.value.receipt is not None
    assert excinfo.value.receipt.path == "external"


# ---------------------------------------------------------------------------
# External clients: request shape + auth, against a mock server / stubs
# ---------------------------------------------------------------------------

class _MockOpenAI(BaseHTTPRequestHandler):
    seen: list[dict] = []

    def log_message(self, *args):  # silence
        pass

    def _reply(self, payload):
        raw = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        _MockOpenAI.seen.append({
            "path": self.path,
            "auth": self.headers.get("Authorization"),
            "content_type": self.headers.get("Content-Type"),
            "body": body,
        })
        if self.path.endswith("/chat/completions"):
            self._reply({"choices": [{"message": {"content": "mock reply"}}]})
        elif self.path.endswith("/images/generations"):
            self._reply({"data": [{"b64_json": base64.b64encode(b"PNG-BYTES").decode()}]})
        elif self.path.endswith("/images/edits"):
            self._reply({"data": [{"b64_json": base64.b64encode(b"EDITED-PNG").decode()}]})
        elif self.path.endswith("/audio/speech"):
            raw = b"MP3-BYTES"
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif self.path.endswith("/audio/transcriptions"):
            self._reply({"text": "hello world"})
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture
def mock_openai(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockOpenAI)
    _MockOpenAI.seen.clear()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("NM_OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_address[1]}/v1")
    yield server
    server.shutdown()
    server.server_close()


def test_openai_chat_real_http_round_trip(mock_openai):
    text = eb.openai_chat([{"role": "user", "content": "hello"}])
    assert text == "mock reply"
    req = _MockOpenAI.seen[-1]
    assert req["path"].endswith("/chat/completions")
    assert req["auth"] == "Bearer sk-test-openai"
    assert json.loads(req["body"])["messages"][0]["content"] == "hello"


def test_openai_image_gen_and_edit_real_http(mock_openai):
    assert eb.openai_image_gen("a cat") == b"PNG-BYTES"
    assert eb.openai_image_edit(b"ORIGINAL", "make it blue") == b"EDITED-PNG"
    edit_req = _MockOpenAI.seen[-1]
    assert "multipart/form-data" in edit_req["content_type"]
    assert b"make it blue" in edit_req["body"]
    assert b"ORIGINAL" in edit_req["body"]


def test_openai_tts_and_stt_real_http(mock_openai):
    assert eb.openai_tts("say hello") == b"MP3-BYTES"
    assert eb.openai_stt(b"FAKE-AUDIO") == "hello world"


def test_openai_clients_unkeyed_raise_naming_key(unkeyed):
    with pytest.raises(eb.ExternalUnavailable, match="OPENAI_API_KEY"):
        eb.openai_chat([{"role": "user", "content": "hi"}])
    with pytest.raises(eb.ExternalUnavailable, match="OPENAI_API_KEY"):
        eb.openai_image_gen("a cat")


def test_pollinations_image_keyed_uses_bearer_and_model(monkeypatch, keyed):
    captured: dict[str, Any] = {}

    def fake_bytes(url, **kw):
        captured["url"] = url
        captured["headers"] = kw.get("headers")
        return b"POLL-PNG"

    monkeypatch.setattr(eb, "_http_bytes", fake_bytes)
    data, degraded = eb.pollinations_image("a red cat", model="flux")
    assert data == b"POLL-PNG"
    assert degraded is False
    assert captured["url"].startswith("https://gen.pollinations.ai/image/a%20red%20cat")
    assert "model=flux" in captured["url"]
    assert captured["headers"]["Authorization"] == "Bearer sk-test-pollinations"


def test_pollinations_image_unkeyed_is_degraded_classic(monkeypatch, unkeyed):
    captured: dict[str, Any] = {}

    def fake_bytes(url, **kw):
        captured["url"] = url
        return b"CLASSIC-JPEG"

    monkeypatch.setattr(eb, "_http_bytes", fake_bytes)
    data, degraded = eb.pollinations_image("a red cat")
    assert data == b"CLASSIC-JPEG"
    assert degraded is True  # keyless classic: logo, rate-limited
    assert captured["url"].startswith("https://image.pollinations.ai/prompt/")


def test_pollinations_video_unkeyed_raises_naming_key(unkeyed):
    with pytest.raises(eb.ExternalUnavailable, match="POLLINATIONS_API_KEY"):
        eb.pollinations_video("a bouncing ball")


def test_pollinations_video_keyed(monkeypatch, keyed):
    captured: dict[str, Any] = {}

    def fake_bytes(url, **kw):
        captured["url"] = url
        captured["headers"] = kw.get("headers")
        return b"MP4-BYTES"

    monkeypatch.setattr(eb, "_http_bytes", fake_bytes)
    assert eb.pollinations_video("a bouncing ball") == b"MP4-BYTES"
    assert captured["url"].startswith("https://gen.pollinations.ai/video/a%20bouncing%20ball")
    assert captured["headers"]["Authorization"] == "Bearer sk-test-pollinations"


def test_removebg_unkeyed_and_keyed(monkeypatch, unkeyed):
    with pytest.raises(eb.ExternalUnavailable, match="REMOVE_BG_API_KEY"):
        eb.removebg_external(b"PNG")
    monkeypatch.setenv("REMOVE_BG_API_KEY", "sk-test-removebg")
    captured: dict[str, Any] = {}

    def fake_bytes(url, **kw):
        captured["url"] = url
        captured["headers"] = kw.get("headers")
        captured["data"] = kw.get("data")
        return b"NOBG-PNG"

    monkeypatch.setattr(eb, "_http_bytes", fake_bytes)
    assert eb.removebg_external(b"PNG") == b"NOBG-PNG"
    assert captured["url"] == "https://api.remove.bg/v1.0/removebg"
    assert captured["headers"]["X-Api-Key"] == "sk-test-removebg"
    assert b"PNG" in captured["data"]


def test_sora_is_never_called():
    # The Sora Videos API was shut down 2026-09-24; no client in this
    # module may reference it as a callable endpoint.
    import pathlib
    src = pathlib.Path(eb.__file__).read_text()
    assert "api.openai.com/v1/videos" not in src
    assert "sora-2" not in src.replace("Sora is retired", "").replace("sora-*", "")


# ---------------------------------------------------------------------------
# Native delegates: honest behaviour on this box
# ---------------------------------------------------------------------------

def _make_png(size=(64, 64), color=(255, 0, 0)):
    pytest.importorskip("PIL")
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_native_image_edit_real_pillow_op():
    pytest.importorskip("PIL")
    out = eb.native_image_edit(_make_png(), "crop square")
    assert out[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(out) > 0


def test_native_chat_unreachable_servers_raise_honestly(monkeypatch):
    monkeypatch.setenv("NM_LLAMA_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("NM_OLLAMA_URL", "http://127.0.0.1:9")
    with pytest.raises(eb.NativeUnavailable, match="no on-box LLM server"):
        eb.native_chat([{"role": "user", "content": "hi"}])


def test_native_removebg_without_rembg_raises_honestly():
    if eb._module_available("rembg"):
        pytest.skip("rembg is installed on this box")
    with pytest.raises(eb.NativeUnavailable):
        eb.native_removebg(_make_png())


# ---------------------------------------------------------------------------
# Probe / status surface
# ---------------------------------------------------------------------------

def test_probe_and_status_run_live():
    probe = eb.probe_system(force=True)
    assert probe.profile_kind in ("termux", "laptop", "workstation")
    report = eb.status_report(probe=probe)
    assert set(report["capabilities"]) == set(eb.CAPABILITIES)
    for cap, dec in report["capabilities"].items():
        assert dec["path"] in ("native", "external", "browser", "unavailable")
        assert dec["reason"]
    text = eb.render_status(probe=probe)
    for cap in eb.CAPABILITIES:
        assert cap in text
    assert "Sora is retired" in text


def test_status_never_leaks_keys(keyed):
    report = eb.status_report(probe=full_probe())
    assert "sk-test-openai" not in json.dumps(report)
    assert "sk-test-pollinations" not in json.dumps(report)
    assert "sk-test-removebg" not in json.dumps(report)


def test_config_from_env_modes(monkeypatch):
    monkeypatch.setenv("NM_BACKENDS_MODE", "external")
    monkeypatch.setenv("NM_BACKENDS_CHAT_MODE", "native")
    cfg = eb.config_from_env()
    assert cfg.mode_for(eb.Capability.CHAT) == "native"
    assert cfg.mode_for(eb.Capability.TTS) == "external"
    assert cfg.mode_for(eb.Capability.STT) == "external"
