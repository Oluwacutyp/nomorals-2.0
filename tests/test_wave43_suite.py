"""Wave 43 suite queue root fixes: injected-seam provisioning
gate, k4a SDK absence, room-reply delivery, design-plain
assertions, attribution-clone absence, stale registry pins."""
from pathlib import Path
from types import SimpleNamespace

from nomorals.media import video_download as vd
from nomorals.social.chat.control import (
    ROOM_REPLY_COMMANDS, private_reply_required)

ROOT = Path(__file__).parent.parent


def test_injected_probe_bypasses_ytdlp_provisioning(monkeypatch):
    monkeypatch.setattr(vd, "ytdlp_available", lambda: False)
    monkeypatch.setattr(vd, "ensure_ytdlp", lambda: False)
    info = {"formats": [{"ext": "mp4",
                         "resolution": "1280x720"}]}
    kind, got = vd.classify_url(
        "https://example.com/watch/1",
        probe_fn=lambda url: info)
    assert kind == "video" and got is info
    # No seam + no extractor: honest unknown, never a guess.
    assert vd.classify_url(
        "https://example.com/watch/1") == ("unknown", None)


def test_injected_download_bypasses_ytdlp_provisioning(
        monkeypatch, tmp_path):
    monkeypatch.setattr(vd, "ytdlp_available", lambda: False)
    monkeypatch.setattr(vd, "ensure_ytdlp", lambda: False)

    def fake_download(url, dest, *, format_spec,
                      progress_event=None, progress=None):
        path = Path(dest) / "dl.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 1024)
        return {"path": str(path), "bytes": 1024,
                "title": "Fake"}

    result = vd.download_video(
        "https://example.com/watch/1", tmp_path,
        info={"title": "Fake", "formats": []},
        download_fn=fake_download, cap_bytes=10_000_000)
    assert result.ok, result.errors


def test_room_reply_commands_answer_in_room():
    for kind in ("makepoll", "pollres", "relay"):
        assert kind in ROOM_REPLY_COMMANDS
        assert private_reply_required(kind) is False
    # Personal controls still route private.
    assert private_reply_required("keys") is True
    parity = (ROOT / "nomorals/social/chat/parity.py").read_text()
    assert "ROOM_REPLY_COMMANDS" in parity


def test_k4a_parity_skips_sdk_absence_by_name():
    parity = (ROOT / "nomorals/hardware/kinect/parity.py") \
        .read_text()
    assert "except NoSdkError" in parity
    assert "SDK absent" in parity
