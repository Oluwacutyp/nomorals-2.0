"""Wave 200: VoiceStudio parity composition."""
from __future__ import annotations

import io
import json
import math
import struct
import wave
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlparse

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.core.http import HttpResponse, RequestError
from nomorals.tools.voicestudio import (
    VOICESTUDIO_QUERY_ACTIONS,
    format_voicestudio_query,
    register,
    voicestudio_is_write,
    voicestudio_query,
)
from nomorals.voice.voicestudio import (
    VoiceStudioClient,
    VoiceStudioError,
    _chunk_text,
    engine_license,
)

SCHEMA = {"openapi": "3.0.0", "paths": {
    "/v1/voices/clone": {"post": {
        "operationId": "cloneVoice", "tags": ["voices"],
        "summary": "Clone a voice",
        "requestBody": {"content": {"multipart/form-data": {
            "schema": {"type": "object", "properties": {
                "name": {"type": "string"},
                "reference": {"type": "string",
                              "format": "binary"}}}}}}}},
    "/v1/voices/design": {"post": {
        "operationId": "designVoice", "tags": ["voices"],
        "summary": "Design a voice",
        "requestBody": {"content": {"application/json": {
            "schema": {"type": "object", "properties": {
                "description": {"type": "string"},
                "name": {"type": "string"}}}}}}}},
    "/v1/dubbing/jobs": {"post": {
        "operationId": "createDubJob", "tags": ["dubbing"],
        "summary": "Dub a video",
        "requestBody": {"content": {"multipart/form-data": {
            "schema": {"type": "object", "properties": {
                "target_language": {"type": "string"},
                "video": {"type": "string",
                          "format": "binary"}}}}}}}},
    "/v1/dubbing/jobs/{job_id}": {"get": {
        "operationId": "getDubJob", "tags": ["dubbing"],
        "summary": "Dub job status"}},
}}
NO_NATIVE = {"openapi": "3.0.0", "paths": {
    "/v1/audio/speech": {"post": {"operationId": "createSpeech"}}}}


def _wav_bytes() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(struct.pack("<800h", *([0] * 800)))
    return buf.getvalue()


class FakeTransport:
    def __init__(self, mode="ok", schema=None, dub_out=""):
        self.mode = mode
        self.schema = SCHEMA if schema is None else schema
        self.dub_out = dub_out
        self.calls = []
        self._polls = 0

    def _resp(self, body, ctype="application/json"):
        return HttpResponse(status=200, body=body,
                            headers={"Content-Type": ctype},
                            url="http://127.0.0.1:3900/x")

    def _json(self, payload):
        return self._resp(json.dumps(payload).encode())

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        if self.mode == "down":
            raise RequestError("connection refused", retryable=True)
        path = urlparse(url).path
        if path == "/health":
            return self._json({"status": "ok", "version": "0.5.7"})
        if path == "/.well-known/voicestudio-speech":
            return self._json({"transports": ["http"],
                               "api_key": "sekret-value"})
        if path == "/v1/audio/voices":
            if self.mode == "garbage-voices":
                return self._json({"voices": "alloy",
                                   "engines": []})
            return self._json({
                "voices": [
                    {"id": "alloy", "name": "Alloy",
                     "engine": "omnivoice", "language": "en"},
                    {"id": "nova", "name": "Nova",
                     "engine": "cosyvoice", "language": "en"},
                    {"id": "echo", "name": "Echo",
                     "engine": "omnivoice", "language": "yo"}],
                "engines": ["omnivoice", "cosyvoice"]})
        if path == "/openapi.json":
            return self._json(self.schema)
        if path.startswith("/v1/dubbing/jobs/"):
            self._polls += 1
            if self.mode == "dub-never" or self._polls == 1:
                return self._json({"status": "running"})
            return self._json({"status": "done",
                               "output_path": self.dub_out})
        raise RequestError(f"fake: no route for GET {path}")

    def post_json(self, url, payload, **kw):
        self.calls.append(("POST-JSON", url, payload))
        if self.mode == "auth":
            raise HTTPError(url, 401, "Unauthorized", {},
                            io.BytesIO(b""))
        if self.mode == "down":
            raise RequestError("connection refused", retryable=True)
        path = urlparse(url).path
        if path == "/v1/audio/speech":
            if self.mode == "error-body":
                return self._json({"error": "model not loaded"})
            return self._resp(_wav_bytes(), "audio/wav")
        if path == "/v1/voices/design":
            return self._json({"id": "vs-design-1",
                               "engine": "omnivoice"})
        raise RequestError(f"fake: no route for POST {path}")

    def post_multipart(self, url, fields=None, files=None, **kw):
        self.calls.append(("POST-MULTIPART", url, fields or {}))
        path = urlparse(url).path
        if path == "/v1/audio/transcriptions":
            return self._json({"text": "hello world",
                               "segments": [{"start": 0.0,
                                             "text": "hello"}],
                               "duration": 1.5})
        if path == "/v1/voices/clone":
            return self._json({"id": "vs-clone-1",
                               "engine": "omnivoice"})
        if path == "/v1/dubbing/jobs":
            return self._json({"job_id": "job-1"})
        raise RequestError(f"fake: no route for POST {path}")

    def request(self, method, url, **kw):
        if method.upper() == "GET":
            return self.get(url, **kw)
        raise RequestError("fake: no route")


def _client(tmp_path, mode="ok", **kw):
    transport = FakeTransport(mode, **kw)
    client = VoiceStudioClient(
        transport=transport, api_key="sekret-value",
        voices_dir=str(tmp_path / "voices"),
        out_dir=str(tmp_path / "out"))
    client._fake = transport
    return client


class Exploding:
    api_key = "sekret-value"
    base_url = "http://user:sekret-value@127.0.0.1:3900"
    voices_dir = "/nowhere/voices"
    out_dir = "/nowhere/out"

    def __getattr__(self, name):
        raise AssertionError(f"client touched: {name}")


def test_catalogue_home_formats_licenses_paged_touch_nothing(tmp_path):
    client = Exploding()
    out = voicestudio_query("actions", client=client, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(VOICESTUDIO_QUERY_ACTIONS) == 14
    assert out["has_more"]
    page2 = voicestudio_query("actions", client=client, limit=5,
                              offset=5)
    names = [r["name"] for r in out["catalogue"] + page2["catalogue"]]
    assert len(names) == len(set(names)) == 10
    filtered = voicestudio_query("actions", query="dub",
                                 client=client)
    assert [r["name"] for r in filtered["catalogue"]] == [
        "dub_status", "dub"]
    formats = voicestudio_query("formats", query="speak",
                                client=client, limit=2, offset=2)
    assert formats["total"] == 6 and formats["count"] == 2
    licenses = voicestudio_query("licenses", client=client)
    assert licenses["ok"] and licenses["total"] >= 2
    assert "CC-BY-NC" in licenses["reply"]
    home = voicestudio_query("home", client=client)
    assert home["ok"] and home["api_key_configured"] is True
    assert "sekret-value" not in json.dumps(home)
    assert "user:" not in home["base_url"]
    assert list(tmp_path.iterdir()) == []


def test_validation_before_client_backend_or_file(tmp_path):
    client = Exploding()
    bad = [
        dict(action=42), dict(action="frobnicate"),
        dict(action="voices", limit=True),
        dict(action="voices", limit=1.5),
        dict(action="voices", limit=0),
        dict(action="voices", offset=-1),
        dict(action="voices", offset="1"),
        dict(action="speak"),
        dict(action="speak", text=42),
        dict(action="speak", text="hi", response_format="exe"),
        dict(action="transcribe", audio="a.wav",
             response_format="wav"),
        dict(action="clone", name="x"),
        dict(action="design"),
        dict(action="dub", video="v.mp4"),
        dict(action="dub_status"),
        dict(action="dub_status", job_id="j", timeout=math.inf),
        dict(action="dub_status", job_id="j", timeout=math.nan),
        dict(action="dub_status", job_id="j", timeout=True),
        dict(action="dub_status", job_id="j", timeout=-1),
        dict(action="status", text="hi"),
        dict(action="voices", audio="a.wav"),
        dict(action="status", timeout=5),
        dict(action="recorded", job_id="j"),
    ]
    for kwargs in bad:
        out = voicestudio_query(client=client, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "sekret-value" not in json.dumps(out)
    assert list(tmp_path.iterdir()) == []


def test_status_voices_recorded_paged_no_repeat_skip(tmp_path):
    client = _client(tmp_path)
    status = voicestudio_query("status", client=client)
    assert status["ok"] and status["version"] == "0.5.7"
    assert "sekret-value" not in json.dumps(status)
    first = voicestudio_query("voices", client=client, limit=2)
    second = voicestudio_query("voices", client=client, limit=2,
                               offset=2)
    assert (first["count"], first["total"], first["has_more"]) == \
        (2, 3, True)
    ids = [v["id"] for v in first["voices"] + second["voices"]]
    assert ids == ["alloy", "nova", "echo"]
    assert first["engines"] == ["omnivoice", "cosyvoice"]
    omni = voicestudio_query("voices", query="omnivoice",
                             client=client)
    assert [v["id"] for v in omni["voices"]] == ["alloy", "echo"]
    for i in range(3):
        client.record_profile(f"p{i}", f"voice{i}", kind="clone",
                              engine="omnivoice")
    rec = voicestudio_query("recorded", client=client, limit=2,
                            offset=2)
    assert rec["total"] == 3 and rec["count"] == 1
    assert rec["recorded"][0]["profile_id"] == "p2"
    assert "voice2" in rec["reply"]


def test_write_verbs_compose_organ_exactly(tmp_path):
    client = _client(tmp_path, dub_out=str(tmp_path / "dub.mp4"))
    spoken = voicestudio_query("speak", text="hello",
                               voice="alloy", client=client)
    assert spoken["ok"] and Path(spoken["path"]).exists()
    assert "hello" not in spoken["reply"]
    audio = tmp_path / "in.wav"
    audio.write_bytes(_wav_bytes())
    heard = voicestudio_query("transcribe", audio=str(audio),
                              client=client)
    assert heard["ok"] and heard["text"] == "hello world"
    cloned = voicestudio_query("clone", name="mine",
                               audio=str(audio), client=client)
    assert cloned["ok"] and cloned["profile_id"] == "vs-clone-1"
    designed = voicestudio_query(
        "design", description="warm narrator", name="warm",
        client=client)
    assert designed["ok"] and designed["profile_id"] == "vs-design-1"
    recorded = voicestudio_query("recorded", client=client)
    assert recorded["total"] == 2
    video = tmp_path / "in.mp4"
    video.write_bytes(b"fake-video")
    dubbed = voicestudio_query("dub", video=str(video),
                               language="yo", client=client)
    assert dubbed["ok"] and dubbed["status"] == "done"
    assert dubbed["path"] == str(tmp_path / "dub.mp4")
    narrated = voicestudio_query("narrate", text="One. Two.",
                                 client=client)
    assert narrated["ok"] and Path(narrated["path"]).exists()
    assert voicestudio_is_write("speak")
    assert voicestudio_is_write("clone")
    assert not voicestudio_is_write("voices")
    assert not voicestudio_is_write("dub-status")


def test_honest_miss_refused_unavailable_upstream(tmp_path):
    down = voicestudio_query("status",
                             client=_client(tmp_path, "down"))
    assert down["ok"] is False
    assert down["error_kind"] == "unavailable"
    assert "docker run" in down["hint"]
    auth = voicestudio_query("speak", text="hi",
                             client=_client(tmp_path, "auth"))
    assert auth["error_kind"] == "refused"
    audio = tmp_path / "in.wav"
    audio.write_bytes(_wav_bytes())
    unsupported = voicestudio_query(
        "clone", name="x", audio=str(audio),
        client=_client(tmp_path, schema=NO_NATIVE))
    assert unsupported["error_kind"] == "refused"
    missing = voicestudio_query(
        "transcribe", audio=str(tmp_path / "nope.wav"),
        client=_client(tmp_path))
    assert missing["error_kind"] == "not_found"
    engine = voicestudio_query(
        "speak", text="hi", client=_client(tmp_path, "error-body"))
    assert engine["error_kind"] == "upstream"
    garbage = voicestudio_query(
        "voices", client=_client(tmp_path, "garbage-voices"))
    assert garbage["error_kind"] == "upstream"
    video = tmp_path / "in.mp4"
    video.write_bytes(b"fake-video")
    timed = voicestudio_query(
        "dub", video=str(video), language="yo", timeout=0.01,
        client=_client(tmp_path, "dub-never"))
    assert timed["ok"] is False
    assert timed["error_kind"] == "upstream"
    assert timed["job_id"] == "job-1"


def test_organ_garbage_and_corrupt_store_root_fixes(tmp_path):
    client = _client(tmp_path)
    assert engine_license(42) .startswith("unknown")
    assert engine_license(None).startswith("unknown")
    for call in (
            lambda: client.speak(42),
            lambda: client.speak("hi", response_format="exe"),
            lambda: client.transcribe(42),
            lambda: client.narrate("hi", chunk_chars=1.5),
            lambda: client.narrate("hi", chunk_chars=True),
            lambda: client.clone_voice(42, "x.wav"),
            lambda: client.design_voice(["warm"]),
            lambda: client.dub_video("v.mp4", "yo",
                                     timeout_s=math.inf),
            lambda: client.poll_dub(42),
            lambda: client.poll_dub("j", timeout_s=math.nan),
            lambda: _chunk_text("hi", 0),
            lambda: _chunk_text(42, 10),
            lambda: VoiceStudioClient(base_url=42),
            lambda: VoiceStudioClient(timeout=math.inf),
            lambda: VoiceStudioClient(timeout=True),
    ):
        with pytest.raises(VoiceStudioError):
            call()
    missing = None
    try:
        client.transcribe(str(tmp_path / "nope.wav"))
    except VoiceStudioError as exc:
        missing = exc
    assert missing is not None and missing.kind == "not_found"
    # Corrupt/garbage profile rows: dropped, never crash or echo.
    store = Path(client.voices_dir) / "voicestudio_profiles.json"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(
        ["junk", 42, {"profile_id": "keep", "name": "Keep",
                      "kind": "clone", "api_key": "sekret-value"}]))
    recorded = client.recorded_profiles()
    assert [r["profile_id"] for r in recorded] == ["keep"]
    assert "sekret-value" not in json.dumps(recorded)
    client.record_profile("new", "New", kind="design")
    assert [r["profile_id"] for r in client.recorded_profiles()] == \
        ["keep", "new"]
    store.write_text("{not json")
    assert client.recorded_profiles() == []
    # Unwritable store is unavailable, not a raw OSError.
    blocker = tmp_path / "blocker"
    blocker.write_text("file, not a dir")
    stuck = VoiceStudioClient(
        transport=FakeTransport(),
        voices_dir=str(blocker / "voices"),
        out_dir=str(tmp_path / "out"))
    with pytest.raises(VoiceStudioError) as excinfo:
        stuck.record_profile("p", "n", kind="clone")
    assert excinfo.value.kind == "unavailable"


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    import nomorals.tools.voicestudio as tool_module
    client = _client(tmp_path)
    monkeypatch.setattr(tool_module, "_CLIENT", client)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_voicestudio(req(
        {"action": "voices", "limit": "2", "offset": "0"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    assert payload["total"] == 3 and payload["has_more"]
    assert "sekret-value" not in raw.decode()
    status, _ctype, raw = svc.h_devon_voicestudio(req(
        body={"action": "speak", "text": "hello"}, command="POST"))
    assert json.loads(raw)["ok"]
    for query, body, command, code in (
            ({"action": "speak", "text": "hi"}, None, "GET", 400),
            ({"action": "clone"}, None, "GET", 400),
            ({"action": "voices", "text": "hi"}, None, "GET", 400),
            ({"action": "voices", "audio": "a.wav"}, None,
             "GET", 400),
            (None, {"action": "transcribe",
                    "audio": str(tmp_path / "nope.wav")},
             "POST", 404),
            (None, {"action": "voices", "limit": True},
             "POST", 400),
            (None, {"action": "voices", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400),
            (None, {"action": "dub_status", "job_id": "j",
                    "timeout": "inf"}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_voicestudio(
                req(query, body=body, command=command))
        assert exc.value.status == code, (query, body)
    monkeypatch.setattr(tool_module, "_CLIENT",
                        _client(tmp_path, "down"))
    with pytest.raises(HttpError) as exc:
        svc.h_devon_voicestudio(req({"action": "status"}))
    assert exc.value.status == 503
    monkeypatch.setattr(tool_module, "_CLIENT",
                        _client(tmp_path, "auth"))
    with pytest.raises(HttpError) as exc:
        svc.h_devon_voicestudio(req(
            body={"action": "speak", "text": "hi"}, command="POST"))
    assert exc.value.status == 403
    monkeypatch.setattr(tool_module, "_CLIENT", client)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/voicestudio",
            "devon_voicestudio") in ROUTES
    assert ("POST", "/v1/devon/voicestudio",
            "devon_voicestudio") in ROUTES
    assert "GET /v1/devon/voicestudio" in ROUTE_DOCS
    assert "POST /v1/devon/voicestudio" in ROUTE_DOCS

    tools = {}

    class _Registry:
        context = SimpleNamespace(settings=None)

        def register(self, name, **kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = tools["voicestudio"]
    assert tool(action="status")["version"] == "0.5.7"
    voices = tool(action="voices")
    assert voices["ok"] and voices["recorded"] == []
    assert tool(action="speak", text="hello")["ok"]
    unknown = tool(action="frobnicate")
    assert unknown["ok"] is False and "status" in unknown["hint"]
    assert tool(action=42)["ok"] is False
    assert format_voicestudio_query(
        {"ok": False, "error": "nope"}) == "Voice studio: nope"
