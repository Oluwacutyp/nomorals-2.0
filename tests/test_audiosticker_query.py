import base64
import json
import os
import shutil
import struct
from types import SimpleNamespace

import pytest

from nomorals.audiosticker.query import (audiosticker_is_write,
                                         audiosticker_query,
                                         format_audiosticker_query)

WHO = {"tenant_id": "tenant-secret", "user_id": "alice-secret",
       "chat_id": "120363-secret@g.us"}
def _png(width=64, height=64):
    import zlib

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width
                   for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height,
                                         8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


PNG_1PX = _png()


def b64(data):
    return base64.b64encode(data).decode()


def wav(seconds=0.25, rate=16000):
    frames = int(seconds * rate)
    data = b"".join(struct.pack("<h", 8000 if i % 2 else -8000)
                    for i in range(frames))
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
            + b"data" + struct.pack("<I", len(data)) + data)


def webp_512():
    payload = bytes([0, 0, 0, 0]) + (511).to_bytes(3, "little") \
        + (511).to_bytes(3, "little")
    chunk = b"VP8X" + struct.pack("<I", len(payload)) + payload
    body = b"WEBP" + chunk
    return b"RIFF" + struct.pack("<I", len(body)) + body


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = audiosticker_query("status", root=root)
    assert out["ok"] and out["stats"]["sessions"] == 0
    assert out["stats"]["transport"] == "fake"
    assert "unverified" in out["stats"]["verification"]
    claims = audiosticker_query("claims", root=root, limit=2)
    assert claims["total"] == 6 and len(claims["items"]) == 2
    assert all("unverified" in c["provenance"] or
               "wire-format" in c["provenance"] for c in claims["items"])
    assert "Audiosticker claims" in format_audiosticker_query(claims)
    parity = audiosticker_query("parity", root=root)
    assert parity["total"] == 3
    tg = audiosticker_query("parity", root=root, platform="telegram")
    assert "voice" in tg["items"][0]["audio_route"]
    assert audiosticker_query("limits", root=root)["limits"][
        "max_audio_seconds"] == 25.0
    assert audiosticker_is_write("arm") and audiosticker_is_write("saudio")
    assert not audiosticker_is_write("session")
    assert not os.path.exists(tmp_path / "home")


def test_scoped_reads_absent_and_parse_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    missing = audiosticker_query("session", root=root, **WHO)
    assert missing["error_kind"] == "not_found"
    assert "tenant-secret" not in str(missing)
    assert audiosticker_query("sessions", root=root, **WHO)["total"] == 0
    pack = audiosticker_query("pack", root=root, **WHO)
    assert pack["pack"]["configured"] is False
    cancel = audiosticker_query("cancel", root=root, **WHO)
    assert cancel["ok"] and cancel["cancelled"] is False
    photo = audiosticker_query("submit_photo", root=root,
                               image_b64=b64(PNG_1PX), **WHO)
    assert photo["error_kind"] == "not_found"
    parsed = audiosticker_query("parse", root=root, text="/saudio cancel")
    assert parsed["ok"] and parsed["intent"]["kind"] == "cancel"
    bad = audiosticker_query("parse", root=root, text="/saudio secret-verb")
    assert bad["ok"] and bad["intent"]["kind"] == "unknown"
    assert not os.path.exists(tmp_path / "home")


def test_arm_photo_audio_build_and_tenant_isolation(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg absent: build honestly unavailable")
    root = str(tmp_path)
    armed = audiosticker_query("arm", root=root, **WHO)
    assert armed["ok"] and armed["session"]["state"] == "armed"
    assert "alice-secret" not in str(armed)
    photo = audiosticker_query("submit_photo", root=root,
                               image_b64=b64(PNG_1PX), **WHO)
    assert photo["session"]["state"] == "awaiting_audio"
    assert photo["session"]["has_image"]
    # Another user in the same chat has no session (no sharing).
    other = audiosticker_query("session", root=root,
                               **{**WHO, "user_id": "bob"})
    assert other["error_kind"] == "not_found"
    built = audiosticker_query("submit_audio", root=root,
                               audio_b64=b64(wav()), **WHO)
    assert built["ok"], built
    assert built["session"]["state"] == "completed"
    assert built["transport"] == "fake"
    assert built["verification"] == "sent-unverified"
    assert built["proto_bytes"] > 0 and built["sticker_bytes"] > 0
    dup = audiosticker_query("submit_audio", root=root,
                             audio_b64=b64(wav()), **WHO)
    assert not dup["ok"]  # exactly-once: no second build
    sessions = audiosticker_query("sessions", root=root, **WHO)
    assert sessions["total"] == 1
    assert "tenant-secret" not in str(sessions)
    assert audiosticker_query("status", root=root)["stats"][
        "completed"] == 1


def test_pack_config_command_and_cancel(tmp_path):
    root = str(tmp_path)
    out = audiosticker_query("set_pack", root=root, pack_name="Cats",
                             pack_author="Alice", **WHO)
    assert out["ok"] and out["pack"]["configured"]
    pack = audiosticker_query("pack", root=root, **WHO)
    assert pack["pack"]["pack_name"] == "Cats"
    other_tenant = audiosticker_query(
        "pack", root=root, **{**WHO, "tenant_id": "other"})
    assert other_tenant["pack"]["configured"] is False
    cmd = audiosticker_query("command", root=root, text="/audiosticker",
                             **WHO)
    assert cmd["ok"] and cmd["intent"] == "arm"
    assert audiosticker_query("session", root=root, **WHO)[
        "session"]["pack_name"] == "Cats"
    status = audiosticker_query("command", root=root,
                                text="/audiosticker status", **WHO)
    assert "armed" in status["reply"]
    cancel = audiosticker_query("cancel", root=root, **WHO)
    assert cancel["cancelled"] is True
    assert audiosticker_query("session", root=root,
                              **WHO)["error_kind"] == "not_found"


def test_preview_waveform_and_exif_stamp(tmp_path):
    root = str(tmp_path / "home")
    ogg = b"OggS" + b"\x00" * 64
    pcm = b"".join(struct.pack("<h", 16000) for _ in range(1600))
    preview = audiosticker_query(
        "preview", root=root, webp_b64=b64(webp_512()), ogg_b64=b64(ogg),
        seconds=2, pcm_b64=b64(pcm))
    assert preview["ok"] and preview["proto_bytes"] > 0
    assert preview["animated"] is False and len(preview["waveform"]) == 64
    assert "unverified" in preview["verification"]
    wrong = audiosticker_query(
        "preview", root=root, webp_b64=b64(webp_512()), ogg_b64=b64(ogg),
        seconds=2, animated=True)
    assert wrong["error_kind"] == "bad_input"
    wave = audiosticker_query("waveform", root=root, pcm_b64=b64(pcm))
    assert wave["buckets"] == 64 and max(wave["waveform"]) == 100
    stamped = audiosticker_query(
        "stamp_pack", root=root, webp_b64=b64(webp_512()),
        pack_name="Cats", pack_author="Alice", emojis=["🐱"])
    assert stamped["ok"] and stamped["size"] > len(webp_512())
    read = audiosticker_query("exif_read", root=root,
                              webp_b64=stamped["webp_b64"])
    assert read["pack"]["pack_name"] == "Cats"
    assert read["pack"]["emojis"] == ["🐱"]
    none = audiosticker_query("exif_read", root=root,
                              webp_b64=b64(webp_512()))
    assert none["error_kind"] == "not_found"
    assert not os.path.exists(tmp_path / "home")


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path / "home")
    cases = (
        {"action": "preview", "webp_b64": b64(webp_512()),
         "ogg_b64": b64(b"OggS" + b"\x00" * 8), "seconds": "false"},
        {"action": "preview", "webp_b64": b64(webp_512()),
         "ogg_b64": b64(b"OggS" + b"\x00" * 8), "seconds": 99},
        {"action": "preview", "webp_b64": b64(b"not webp at all"),
         "ogg_b64": b64(b"OggS" + b"\x00" * 8), "seconds": 2},
        {"action": "submit_photo", **WHO, "image_b64": b64(b"junkjunk")},
        {"action": "submit_audio", **WHO, "audio_b64": "!!!"},
        {"action": "stamp_pack", "webp_b64": b64(webp_512()),
         "pack_name": "Cats", "pack_author": "Alice", "emojis": "🐱"},
        {"action": "arm", "tenant_id": "t1"},  # unscoped
        {"action": "arm", **WHO, "tenant_id": "../secret"},
        {"action": "sessions", **WHO, "state_filter": "false"},
        {"action": "set_pack", **WHO, "pack_name": "Cats"},
        {"action": "command", **WHO, "text": "/audiosticker secret-verb"},
        {"action": "status", "limit": "false"},
        {"action": "status", "bogus": 1},
        {"action": "nope"},
    )
    for kw in cases:
        out = audiosticker_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not os.path.exists(tmp_path / "home")
    assert audiosticker_query("status", root="   ")["error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_and_sibling_strictness(tmp_path):
    d = tmp_path / "audiosticker"; d.mkdir(); f = d / "sessions.db"
    f.write_bytes(b"not sqlite at all.....")
    out = audiosticker_query("status", root=str(tmp_path))
    assert out["error_kind"] == "unavailable"
    assert "quarantined by name" in out["error"]
    assert f.read_bytes().startswith(b"not sqlite")
    real = tmp_path / "real"; real.mkdir(); link = tmp_path / "link"
    link.symlink_to(real)
    assert audiosticker_query("status", root=str(link))[
        "error_kind"] == "refused"
    from nomorals.audiosticker.commands import parity_plan, parse_command
    from nomorals.audiosticker.exif import PackMetadata, WebPError
    from nomorals.audiosticker.media import (MediaError,
                                             waveform_from_pcm_s16le)
    from nomorals.audiosticker.protocol import (StickerMedia, WireError,
                                                decode_fields,
                                                encode_varint)
    from nomorals.audiosticker.session import Principal, SessionError
    assert parse_command(123) is None
    with pytest.raises(ValueError):
        parse_command("/saudio", has_video_attachment="false")
    assert parity_plan("secret-platform").platform == "other"
    with pytest.raises(SessionError):
        Principal("../secret", "u1", "c1")
    with pytest.raises(WebPError):
        PackMetadata("id", "Cats", "Alice", emojis="🐱")
    with pytest.raises(MediaError):
        waveform_from_pcm_s16le("bare-string")
    with pytest.raises(MediaError):
        waveform_from_pcm_s16le(b"\x00\x00", buckets="false")
    with pytest.raises(WireError):
        encode_varint(True)
    with pytest.raises(WireError):
        decode_fields("bare-string")
    with pytest.raises(WireError):
        StickerMedia(is_animated="false").encode()


def test_endpoint_post_only_and_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import (ROUTES, ROUTE_DOCS,
                                              DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/audiosticker", "devon_audiosticker") in ROUTES
    assert "GET /v1/devon/audiosticker" in ROUTE_DOCS
    assert "POST /v1/devon/audiosticker" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_audiosticker(
        req("GET", {"action": "claims"}))
    assert status == 200 and json.loads(raw)["total"] == 6
    assert "reply" not in json.loads(raw)
    assert not os.path.exists(tmp_path / "audiosticker")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_audiosticker(req("GET", {"action": "arm"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_audiosticker(req("GET", {"action": "session",
                                             "tenant_id": "t1"}))
    with pytest.raises(HttpError):
        svc.h_devon_audiosticker(req("POST", body={
            "action": "preview", "seconds": "false"}))
    status, _ct, raw = svc.h_devon_audiosticker(req("POST", body={
        "action": "arm", **WHO}))
    assert status == 200
    assert "tenant-secret" not in raw.decode()
    assert "alice-secret" not in raw.decode()
    from nomorals.audiosticker.__main__ import main
    assert main(["status", "--root", str(tmp_path)]) == 0
    assert main(["claims", "--root", str(tmp_path), "--limit", "2"]) == 0
    assert main(["session", "--root", str(tmp_path), "--tenant",
                 "tenant-secret", "--user", "alice-secret",
                 "--chat", "120363-secret@g.us"]) == 0
