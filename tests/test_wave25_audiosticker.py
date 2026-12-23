"""Wave 25 Builder F: WA audio stickers. Fake transport/runner; no traffic,
no credentials. Real-ffmpeg tests generate tiny media locally and skip
honestly when ffmpeg/encoders are absent."""
import math
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from nomorals.audiosticker import commands, exif, media, protocol, session
from nomorals.audiosticker.media import (FfmpegProbe, MediaPipeline, RunResult,
                                         waveform_from_pcm_s16le,
                                         waveform_from_samples)
from nomorals.audiosticker.protocol import (AudioMedia, AudioStickerMessage,
                                            Provenance, StickerMedia)
from nomorals.audiosticker.service import AudioStickerService
from nomorals.audiosticker.session import (Principal, SessionError,
                                           SessionState, SessionStore)

P = Principal("tenant-a", "user-1", "chat-1")


# --- protocol claims: arithmetic + labels + round-trip ------------------------

def test_claimed_tags_arithmetic():
    assert protocol.MESSAGE_STICKER_FIELD.number == 26
    assert protocol.MESSAGE_STICKER_FIELD.tag == 210
    assert protocol.FUTURE_PROOF_AUDIO_STICKER_FIELD.number == 134
    assert protocol.FUTURE_PROOF_AUDIO_STICKER_FIELD.tag == 1074
    # tag bytes on the wire: 210 -> d2 01 ; 1074 -> b2 08
    assert protocol.encode_tag(26, 2) == bytes([0xD2, 0x01])
    assert protocol.encode_tag(134, 2) == bytes([0xB2, 0x08])


def test_every_claim_is_labelled_unverified():
    for claim in protocol.ALL_CLAIMS:
        assert claim.provenance in (Provenance.CLAIMED_UNVERIFIED,
                                    Provenance.ASSUMED_UNVERIFIED), claim
    assert protocol.MESSAGE_STICKER_FIELD.provenance is \
        Provenance.CLAIMED_UNVERIFIED
    assert protocol.FUTURE_PROOF_AUDIO_STICKER_FIELD.provenance is \
        Provenance.CLAIMED_UNVERIFIED


def _sample_msg():
    return AudioStickerMessage(
        sticker=StickerMedia(url="https://x/s", file_sha256=b"\x01" * 32,
                             file_length=12345, is_animated=True),
        audio=AudioMedia(url="https://x/a", file_sha256=b"\x02" * 32,
                         file_length=6789, seconds=7, ptt=True,
                         waveform=bytes(range(64))))


def test_future_proof_round_trip():
    msg = _sample_msg()
    blob = protocol.encode_future_proof(msg)
    assert protocol.decode_fields(blob)[0].number == 134
    back = protocol.decode_future_proof(blob)
    assert back == msg


def test_message_level_and_sticker_plus_audio_shapes():
    msg = _sample_msg()
    assert protocol.decode_fields(protocol.encode_message_level(msg))[0].number == 134
    fields = protocol.decode_fields(
        protocol.encode_sticker_plus_audio(msg.sticker, msg.audio))
    assert [f.number for f in fields] == [26, 8]


def test_unknown_fields_round_trip_byte_exact():
    raw = protocol.encode_length_field(99, b"mystery") + \
        protocol.encode_varint_field(100, 424242)
    fields = protocol.decode_fields(raw)
    assert b"".join(f.encode() for f in fields) == raw
    msg = AudioStickerMessage.decode(
        _sample_msg().encode() + protocol.encode_length_field(77, b"keepme"))
    assert msg.unknown[0].number == 77
    assert AudioStickerMessage.decode(msg.encode()).unknown[0].value == b"keepme"


def test_wire_errors_are_typed():
    with pytest.raises(protocol.WireError):
        protocol.decode_fields(b"\xd2\x01\x05ab")      # truncated payload
    with pytest.raises(protocol.WireError):
        protocol.decode_fields(b"\x00")                 # field 0
    with pytest.raises(protocol.WireError):
        protocol.decode_future_proof(protocol.encode_varint_field(1, 1))


def test_proto_extension_plan_forbids_monkeypatch():
    plan = " ".join(protocol.ProtoExtensionPlan().steps).lower()
    assert "never" in plan and "monkey" not in plan.replace(
        "no monkeypatching", "") or "patch generated" in plan


# --- EXIF / RIFF ---------------------------------------------------------------

def _vp8l_webp(w=512, h=512):
    bits = (w - 1) | ((h - 1) << 14)
    payload = b"\x2f" + bits.to_bytes(4, "little") + b"\x00" * 10
    return exif.build_webp([exif.Chunk(b"VP8L", payload)])


def test_exif_round_trip_simple_webp_gets_vp8x():
    meta = exif.PackMetadata("pack-1", "My Pack", "Author", ("🔥",))
    out = exif.write_pack_metadata(_vp8l_webp(), meta)
    chunks = exif.parse_webp(out)
    assert [c.fourcc for c in chunks] == [b"VP8X", b"VP8L", b"EXIF"]
    assert chunks[0].payload[0] & exif.VP8X_FLAG_EXIF
    assert exif.canvas_size(chunks) == (512, 512)
    assert exif.read_pack_metadata(out) == meta
    assert struct.unpack_from("<I", out, 4)[0] == len(out) - 8


def test_exif_replace_and_strip():
    one = exif.write_pack_metadata(_vp8l_webp(),
                                   exif.PackMetadata("a", "A", "X"))
    two = exif.write_pack_metadata(one, exif.PackMetadata("b", "B", "Y"))
    assert [c.fourcc for c in exif.parse_webp(two)].count(b"EXIF") == 1
    assert exif.read_pack_metadata(two).pack_name == "B"
    stripped = exif.strip_pack_metadata(two)
    assert exif.read_pack_metadata(stripped) is None


def test_exif_odd_chunk_padding_and_bad_input():
    odd = exif.build_webp([exif.Chunk(b"VP8L", b"\x2f" + b"\xff\x3f\xff\x3f" + b"z")])
    out = exif.write_pack_metadata(odd, exif.PackMetadata("p", "N", "A"))
    assert exif.read_pack_metadata(out).pack_id == "p"  # parses past padding
    with pytest.raises(exif.WebPError):
        exif.parse_webp(b"not a webp at all")


def test_exif_payload_tiff_layout():
    payload = exif.build_exif_payload(exif.PackMetadata("id", "N", "A"))
    assert payload[:4] == b"II*\x00"
    assert payload[10:12] == b"AW"  # tag 0x5741, little-endian on disk
    assert exif.parse_exif_payload(payload).pack_name == "N"


# --- media: waveform, ladder, validation, fake runner --------------------------

def test_waveform_pure_python():
    assert waveform_from_samples([]) == bytes(64)
    loud = waveform_from_samples([0] * 100 + [30000] * 100)
    assert len(loud) == 64 and max(loud) == 100 and loud[0] == 0
    pcm = struct.pack("<4h", 0, 1000, -2000, 500)
    assert max(waveform_from_pcm_s16le(pcm, buckets=4)) == 100


def _fake_webp(animated=False):
    flags = exif.VP8X_FLAG_ANIMATION if animated else 0
    vp8x = bytes([flags, 0, 0, 0]) + (511).to_bytes(3, "little") * 2
    chunks = [exif.Chunk(b"VP8X", vp8x)]
    if animated:
        chunks.append(exif.Chunk(b"ANIM", b"\x00" * 6))
    chunks.append(exif.Chunk(b"VP8L", b"\x2f" + b"\xff\x3f\xff\x3f" + b"\x00" * 8))
    return exif.build_webp(chunks)


class FakeRunner:
    """Writes canned outputs; webp size depends on -q:v to exercise ladder."""
    def __init__(self, oversize_until_q=50):
        self.calls = []
        self.oversize_until_q = oversize_until_q

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        if argv[-1] == "-":  # pcm to stdout: 2s of sine-ish samples
            samples = [int(12000 * math.sin(i / 20)) for i in range(32000)]
            return RunResult(0, struct.pack(f"<{len(samples)}h", *samples))
        dst = Path(argv[-1])
        if dst.suffix == ".webp":
            q = int(argv[argv.index("-q:v") + 1])
            animated = "libwebp_anim" in argv
            data = _fake_webp(animated)
            if q > self.oversize_until_q:
                data += b"\x00" * (media.MAX_WEBP_BYTES + 1)
            dst.write_bytes(data)
        else:
            dst.write_bytes(b"OggS" + b"\x00" * 200)
        return RunResult(0)


def _pipeline(runner):
    return MediaPipeline(probe=FfmpegProbe("/fake/ffmpeg", "/fake/ffprobe",
                                           True, True), runner=runner)


def test_budget_ladder_reduces_quality_until_fits(tmp_path):
    runner = FakeRunner(oversize_until_q=50)
    out = _pipeline(runner).convert_sticker("in.mp4", tmp_path / "s.webp")
    assert len(out.data) <= media.MAX_WEBP_BYTES
    assert out.attempt.quality == 50 and out.attempts_tried == 3
    assert media.BUDGET_LADDER[0].fps > media.BUDGET_LADDER[-1].fps


def test_budget_ladder_exhaustion_is_honest_error(tmp_path):
    with pytest.raises(media.ConstraintError):
        _pipeline(FakeRunner(oversize_until_q=-1)).convert_sticker(
            "in.mp4", tmp_path / "s.webp")


def test_missing_ffmpeg_is_typed_failure_not_fake_success(tmp_path):
    pipe = MediaPipeline(probe=FfmpegProbe(None, None), runner=FakeRunner())
    with pytest.raises(media.MediaError, match="ffmpeg not found"):
        pipe.convert_sticker("x.png", tmp_path / "s.webp")


def test_convert_audio_ptt_waveform_seconds(tmp_path):
    out = _pipeline(FakeRunner()).convert_audio("in.mp3", tmp_path / "a.ogg")
    assert out.ptt and out.mimetype == "audio/ogg; codecs=opus"
    assert out.seconds == 2 and len(out.waveform) == 64 and max(out.waveform) == 100


def test_argv_constraints():
    argv = media.webp_argv("ffmpeg", "in.mov", "out.webp", media.BUDGET_LADDER[0])
    joined = " ".join(argv)
    assert "scale=512:512" in joined and "pad=512:512" in joined
    a = " ".join(media.audio_argv("ffmpeg", "in.mp3", "out.ogg"))
    assert "libopus" in a and "-t 25.0" in a and "ogg" in a


def test_validation():
    assert media.validate_webp(b"x" * 10, (512, 512)).ok
    assert not media.validate_webp(b"x" * (media.MAX_WEBP_BYTES + 1),
                                   (512, 512)).ok
    assert not media.validate_webp(b"x", (256, 512)).ok
    assert not media.validate_audio(30, 100).ok
    assert media.validate_audio(25, 100).ok


def test_ffprobe_json_parse():
    info = media.parse_ffprobe_json(
        b'{"format":{"duration":"4.5","format_name":"mov"},'
        b'"streams":[{"codec_type":"video","width":640,"height":480},'
        b'{"codec_type":"audio"}]}')
    assert info.duration_s == 4.5 and info.has_video and info.has_audio
    assert (info.width, info.height) == (640, 480)


# --- session state machine ------------------------------------------------------

class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


def _store(tmp_path, clock=None):
    return SessionStore(tmp_path / "s.db", clock=clock or Clock())


def test_photo_then_audio_within_60s_exactly_once(tmp_path):
    clock = Clock()
    store = _store(tmp_path, clock)
    store.arm(P)
    s = store.submit_photo(P, "photo.jpg")
    assert s.state is SessionState.AWAITING_AUDIO
    assert s.deadline == clock.t + 60
    clock.t += 59
    ready = store.submit_audio(P, "audio.ogg")
    assert ready.state is SessionState.READY
    with pytest.raises(SessionError, match="exactly once"):
        store.submit_audio(P, "audio2.ogg")
    done = store.complete(ready.id, "msg-1")
    assert done.state is SessionState.COMPLETED and done.result_ref == "msg-1"


def test_audio_after_60s_expires(tmp_path):
    clock = Clock()
    store = _store(tmp_path, clock)
    store.arm(P)
    store.submit_photo(P, "photo.jpg")
    clock.t += 61
    with pytest.raises(SessionError):
        store.submit_audio(P, "late.ogg")
    assert store.active(P) is None


def test_video_auto_path_and_caption_arm(tmp_path):
    store = _store(tmp_path)
    ready = store.submit_video(P, "clip.mp4")  # no prior arm: caption flow
    assert ready.state is SessionState.READY and ready.video_ref == "clip.mp4"


def test_cancel_and_audio_before_photo(tmp_path):
    store = _store(tmp_path)
    store.arm(P)
    with pytest.raises(SessionError, match="photo"):
        store.submit_audio(P, "a.ogg")
    assert store.cancel(P) and not store.cancel(P)


def test_per_tenant_user_chat_isolation(tmp_path):
    store = _store(tmp_path)
    other = Principal("tenant-b", "user-1", "chat-1")
    store.arm(P)
    store.submit_photo(P, "mine.jpg")
    with pytest.raises(SessionError):
        store.submit_audio(other, "theirs.ogg")
    assert store.active(P).image_ref == "mine.jpg"
    assert store.active(other) is None


def test_pack_config_per_tenant_and_durability(tmp_path):
    store = _store(tmp_path)
    store.set_pack_config("tenant-a", "Alpha Pack", "Alice")
    assert store.pack_config("tenant-a") == ("Alpha Pack", "Alice")
    assert store.pack_config("tenant-b") == ("Audio Stickers", "Devon")
    store.arm(P)
    store.submit_photo(P, "p.jpg")
    store.close()
    reopened = SessionStore(tmp_path / "s.db", clock=Clock())
    assert reopened.active(P).state is SessionState.AWAITING_AUDIO
    assert reopened.pack_config("tenant-a")[0] == "Alpha Pack"


# --- commands + parity ----------------------------------------------------------

def test_command_parsing():
    assert commands.parse_command("audiosticker").kind is commands.IntentKind.ARM
    assert commands.parse_command(".saudio").kind is commands.IntentKind.ARM
    assert commands.parse_command("audiosticker cancel").kind is \
        commands.IntentKind.CANCEL
    assert commands.parse_command("audiosticker", has_video_attachment=True).kind \
        is commands.IntentKind.ARM_VIDEO
    pack = commands.parse_command('audiosticker pack "My Pack" "Jane Doe"')
    assert (pack.pack_name, pack.pack_author) == ("My Pack", "Jane Doe")
    assert commands.parse_command("hello there") is None
    assert commands.parse_command("audiosticker bogus").kind is \
        commands.IntentKind.UNKNOWN


def test_telegram_parity_is_honest_degradation():
    tg = commands.parity_plan("telegram")
    assert "video sticker" in tg.sticker_route
    assert "custom emoji" in tg.sticker_route
    assert "voice" in tg.audio_route and tg.degraded
    wa = commands.parity_plan("whatsapp")
    assert "unverified" in wa.audio_route


# --- service end-to-end with fakes ----------------------------------------------

class FakeTransport:
    def __init__(self): self.sent = []
    def send_audio_sticker(self, principal, proto_bytes, sticker_webp,
                           audio_ogg, session_id):
        self.sent.append((principal, proto_bytes, sticker_webp, audio_ogg))
        return "fake-msg-1"


def _service(tmp_path):
    store = _store(tmp_path)
    store.set_pack_config("tenant-a", "Alpha Pack", "Alice")
    transport = FakeTransport()
    svc = AudioStickerService(store, _pipeline(FakeRunner()), transport,
                              tmp_path / "work")
    return svc, transport


def test_service_photo_audio_flow(tmp_path):
    svc, transport = _service(tmp_path)
    assert "photo" in svc.handle_command(P, "saudio")
    svc.on_photo(P, "photo.jpg")
    result = svc.on_audio(P, "voice.ogg")
    assert result.message_ref == "fake-msg-1"
    assert result.session.state is SessionState.COMPLETED
    meta = exif.read_pack_metadata(result.sticker_webp)
    assert (meta.pack_name, meta.publisher) == ("Alpha Pack", "Alice")
    msg = protocol.decode_future_proof(result.proto_bytes)
    assert msg.audio.ptt and msg.audio.seconds == 2
    assert len(msg.audio.waveform) == 64
    assert len(transport.sent) == 1


def test_service_video_auto_flow(tmp_path):
    svc, transport = _service(tmp_path)
    ref = svc.handle_command(P, "audiosticker", has_video_attachment=True,
                             video_ref="clip.mp4")
    assert ref == "fake-msg-1"
    _, proto, webp, _ = transport.sent[0]
    assert protocol.decode_future_proof(proto).sticker.is_animated
    assert exif.is_animated(exif.parse_webp(webp))


# --- real ffmpeg, tiny generated media (honest skip) -----------------------------

@pytest.mark.skipif(not shutil.which("ffmpeg"),
                    reason="ffmpeg absent: pipeline honestly unavailable")
def test_real_ffmpeg_tiny_video_and_audio(tmp_path):
    probe = media.probe_ffmpeg()
    if not (probe.has_libwebp_anim and probe.has_libopus):
        pytest.skip("ffmpeg present but libwebp_anim/libopus encoder missing")
    src = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i",
         "testsrc=duration=1:size=320x240:rate=10", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=1", "-shortest", str(src)],
        check=True, capture_output=True)
    pipe = MediaPipeline(probe=probe)
    sticker = pipe.convert_sticker(src, tmp_path / "s.webp", animated=True)
    chunks = exif.parse_webp(sticker.data)
    assert exif.canvas_size(chunks) == (512, 512)
    assert len(sticker.data) <= media.MAX_WEBP_BYTES
    assert exif.is_animated(chunks)
    audio = pipe.convert_audio(src, tmp_path / "a.ogg", duration_hint_s=1)
    assert audio.data[:4] == b"OggS" and audio.seconds == 1
    assert len(audio.waveform) == 64
    info = media.probe_media(src, probe)
    assert info.has_video and info.has_audio
