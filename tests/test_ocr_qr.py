"""OCR + QR in chat: /ocr on the vision organ's tesseract, /qr
both ways (generate via the qrcode lib, read via the vision
organ's decoder — pyzbar first, OpenCV QRCodeDetector fallback).

Network-free throughout. The live round-trip tests run only when
the real rungs are present on the box (qrcode + a decoder;
tesseract binary) and skip honestly otherwise — the skip reason
names the missing rung, so a green suite never pretends a rung
was exercised. The seam tests (stubbed reader / stubbed OCR fn /
patched backend cache) run everywhere.
"""
from __future__ import annotations

import io
import shutil
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from nomorals.agents.partner.runtime_makers import RuntimeMakersMixin
from nomorals.social.chat.base import ChatKind
from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_GROUPS,
    LIST_ONELINERS,
    PUBLIC_COMMANDS,
    whatsapp_menu,
)
from nomorals.social.chat.expression import ProviderHealth
from nomorals.social.chat.makers import (
    MAKER_COMMANDS,
    MakerError,
    MakerService,
    make_qr_png,
    ocr_image,
    read_qr_codes,
)
from nomorals.vision.native import NativeUnavailable


# ── availability probes (import-time, no side effects) ────────

def _importable(name: str) -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


QR_GEN = _importable("qrcode")
QR_DECODE = _importable("pyzbar") or _importable("cv2")
TESSERACT = shutil.which("tesseract") is not None

needs_qr_roundtrip = pytest.mark.skipif(
    not (QR_GEN and QR_DECODE),
    reason=("QR round-trip needs the qrcode lib + a decoder "
            f"(qrcode={QR_GEN}, pyzbar/cv2={QR_DECODE})"))
needs_ocr = pytest.mark.skipif(
    not TESSERACT,
    reason="OCR needs the tesseract binary (apt install tesseract-ocr)")


# ── fixtures ─────────────────────────────────────────────────

def _text_png(text: str, size=(900, 220)) -> bytes:
    """A photo with real rendered words in it — large, high
    contrast, the way tesseract likes it."""
    img = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=72)
    except TypeError:  # noqa: BLE001 - older Pillow: no size kwarg
        font = ImageFont.load_default()
    draw.text((20, 60), text, fill=(0, 0, 0), font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _service(tmp_path, **kw) -> MakerService:
    kw.setdefault("media_dir", tmp_path / "maker_media")
    kw.setdefault("health", ProviderHealth())
    return MakerService(**kw)


# ── QR: generate → decode round-trip (real rungs) ─────────────

@needs_qr_roundtrip
def test_qr_roundtrip_generate_then_decode():
    from nomorals.vision import native as vision_native

    text = "https://example.com/join?room=builders"
    png = make_qr_png(text)
    assert Image.open(io.BytesIO(png)).format == "PNG"
    codes = read_qr_codes(png)
    assert [c["data"] for c in codes] == [text]
    # The method names the backend that actually decoded it.
    assert vision_native._backend("pyzbar") is not None or \
        vision_native._backend("cv2") is not None
    # The native shape carries a real bounding box, not a zeroed
    # placeholder (OpenCV's corner points need normalising).
    native = vision_native.read_qr(png)
    box = (native["codes"][0].get("bbox_1000") or {})
    assert box.get("w", 0) > 0 and box.get("h", 0) > 0


@needs_qr_roundtrip
def test_qr_roundtrip_plain_text_and_unicode():
    png = make_qr_png("hello builders — ola 123")
    codes = read_qr_codes(png)
    assert codes and codes[0]["data"] == "hello builders — ola 123"


@needs_qr_roundtrip
def test_qr_decode_plain_photo_finds_nothing():
    codes = read_qr_codes(_text_png("HELLO OCR 1234"))
    assert codes == []


def test_qr_generate_empty_is_usage():
    with pytest.raises(MakerError) as err:
        make_qr_png("   ")
    assert "usage: /qr" in str(err.value)


def test_qr_read_no_decoder_is_an_honest_line(monkeypatch):
    """Neither pyzbar nor OpenCV: the unavailable line names both
    installs instead of pretending no code was found."""
    import nomorals.vision.native as native

    monkeypatch.setitem(native._BACKENDS, "pyzbar", None)
    monkeypatch.setitem(native._BACKENDS, "cv2", None)
    with pytest.raises(NativeUnavailable) as err:
        native.read_qr(_text_png("HELLO"))
    assert "pyzbar" in str(err.value) and "opencv" in str(err.value).lower()


def test_qr_read_maps_the_vision_shape():
    codes = read_qr_codes(
        _text_png("HELLO"),
        reader=lambda data: {"count": 1, "method": "pyzbar-zbar",
                             "codes": [{"type": "QRCODE",
                                        "data": "https://example.com/x",
                                        "bbox_1000": {}}]})
    assert codes == [{"type": "QRCODE", "data": "https://example.com/x"}]


def test_qr_read_surfaces_the_unavailable_rung():
    def reader(data):
        raise NativeUnavailable("QR/barcode reading needs pyzbar")

    with pytest.raises(MakerError) as err:
        read_qr_codes(_text_png("HELLO"), reader=reader)
    assert "pyzbar" in str(err.value)


# ── OCR: real tesseract when present, seams always ───────────

@needs_ocr
def test_ocr_reads_rendered_text():
    from nomorals.vision.native import ocr_text

    out = ocr_text(_text_png("HELLO OCR 1234"))
    text = str(out.get("text") or "").upper()
    assert "HELLO" in text and "1234" in text
    assert out.get("words", 0) >= 2
    assert str(out.get("method") or "").startswith("tesseract")


@needs_ocr
def test_ocr_image_wrapper_shape():
    out = ocr_image(_text_png("HELLO OCR 1234"))
    assert "HELLO" in str(out.get("text") or "").upper()
    assert str(out.get("method") or "").startswith("tesseract")
    assert isinstance(out.get("mean_conf"), (int, float))


def test_ocr_service_maps_the_stub():
    def ocr_fn(data, language="eng"):
        assert language == "fra"
        return {"text": "bonjour monde", "mean_conf": 91.5, "words": 2,
                "language": "fra", "method": "tesseract"}

    svc = MakerService(media_dir=None, ocr_fn=ocr_fn)
    out = svc.ocr(b"fake-png-bytes", language="fra")
    assert out == {"ok": True, "text": "bonjour monde", "mean_conf": 91.5,
                   "words": 2, "language": "fra", "method": "tesseract"}


def test_ocr_missing_binary_is_an_honest_line(monkeypatch):
    """No tesseract binary: the MakerError carries the install
    hint verbatim — never a guessed transcription."""
    import nomorals.vision.native as native

    monkeypatch.setattr(native, "_tesseract_binary",
                        lambda *a, **k: None)
    with pytest.raises(MakerError) as err:
        ocr_image(_text_png("HELLO"))
    assert "tesseract" in str(err.value)


def test_ocr_service_missing_binary_is_ok_false(monkeypatch):
    import nomorals.vision.native as native

    monkeypatch.setattr(native, "_tesseract_binary",
                        lambda *a, **k: None)
    svc = MakerService(media_dir=None)
    out = svc.ocr(_text_png("HELLO"))
    assert out["ok"] is False
    assert "tesseract" in out["reason"]


# ── registry: /ocr rides every table /qr already rides ───────

def test_ocr_registry_presence_all_tables():
    flat = [k for _, ks in LIST_GROUPS for k in ks]
    assert "ocr" in MAKER_COMMANDS
    assert "ocr" in CONTROL_COMMANDS
    assert "ocr" in PUBLIC_COMMANDS
    assert "ocr" in COMMAND_DETAILS
    assert "ocr" in LIST_ONELINERS
    assert flat.count("ocr") == 1
    details = COMMAND_DETAILS["ocr"]
    assert details["usage"].startswith("/ocr")
    assert details["example"] == "/ocr"


def test_ocr_renders_in_the_whatsapp_menu():
    menu = whatsapp_menu()
    assert "/ocr" in menu
    assert "/qr" in menu


# ── handler: /ocr + /qr read through the makers mixin ────────

from nomorals.agents.partner.runtime_expression import (  # noqa: E402
    RuntimeExpressionMixin,
)
from nomorals.agents.partner.runtime_group import (  # noqa: E402
    RuntimeGroupMixin,
)

BOT_KEY = "telegram-bot:-100123"


class _Chat:
    def __init__(self, platform, key, kind=ChatKind.GROUP):
        self.platform = platform
        self.key = key
        self.chat_id = key.split(":", 1)[1]
        self.title = "Builders"
        self.kind = kind


class _Msg:
    def __init__(self, chat, **kw):
        self.chat = chat
        self.meta = kw.get("meta") or {}
        self.sender_id = kw.get("sender_id", "7")
        self.sender = kw.get("sender", "Ada")
        self.sender_username = kw.get("sender_username", "ada")
        self.text = kw.get("text", "")
        self.message_id = kw.get("message_id", "55")
        self.reply_to = kw.get("reply_to", "")
        self.media = kw.get("media") or []


class _Adapter:
    def __init__(self):
        self.media_sent = []
        self._bot_id = 4242
        self.bot_status = "administrator"

    def get_me(self):
        return {"id": self._bot_id, "username": "Nomorals_bot"}

    def admin_member(self, chat, user_id):
        return {"ok": True, "result": {"status": self.bot_status}}

    def send_media(self, chat, ref, caption=""):
        self.media_sent.append((ref, caption))
        return SimpleNamespace(ok=True, message_id="9",
                               media_file_id="", error="")


class _Gateway:
    def __init__(self, adapters):
        self.adapters = adapters
        self.sent = []

    def send(self, platform, chat, text, **kw):
        self.sent.append((platform, text))
        return SimpleNamespace(ok=True, message_id="1")


class _Runtime(RuntimeMakersMixin, RuntimeExpressionMixin,
               RuntimeGroupMixin):
    def __init__(self, tmp_path, adapters, operators=()):
        self.sent = []
        self.gateway = _Gateway(adapters)
        self.operators = set(operators)
        self.context = SimpleNamespace(settings=SimpleNamespace(
            workspace_dir=str(tmp_path)))

    def _send(self, chat, text, **kw):
        self.sent.append(text)
        return SimpleNamespace(ok=True, message_id="1")

    def _is_operator(self, message):
        return str(message.sender_id or "") in self.operators


def _rig(tmp_path, service=None, platform="telegram-bot",
         key=BOT_KEY):
    adapter = _Adapter()
    rt = _Runtime(tmp_path, {platform: adapter}, operators={"99"})
    chat = _Chat(platform, key)
    rt._makers_service_obj = service or _service(tmp_path)
    return rt, adapter, chat


def test_handler_ocr_reads_a_photo(tmp_path):
    def ocr_fn(data, language="eng"):
        return {"text": "HELLO OCR 1234", "mean_conf": 93.0,
                "words": 3, "language": "eng", "method": "tesseract"}

    photo = tmp_path / "photo.png"
    photo.write_bytes(_text_png("HELLO OCR 1234"))
    svc = _service(tmp_path, ocr_fn=ocr_fn)
    rt, _adapter, chat = _rig(tmp_path, service=svc)
    msg = _Msg(chat, media=[SimpleNamespace(
        path=str(photo), kind="image", file_id="")])
    out = rt._control_makers("ocr", "", msg)
    assert out == "HELLO OCR 1234"


def test_handler_ocr_no_photo_is_a_usage_line(tmp_path):
    rt, _adapter, chat = _rig(tmp_path)
    out = rt._control_makers("ocr", "", _Msg(chat))
    assert "reply to a photo with /ocr" in out
    out = rt._control_makers("ocr", "", None)
    assert out.startswith("usage:")


def test_handler_ocr_bad_tail_is_a_usage_line(tmp_path):
    photo = tmp_path / "photo.png"
    photo.write_bytes(_text_png("HELLO"))
    rt, _adapter, chat = _rig(tmp_path)
    msg = _Msg(chat, media=[SimpleNamespace(
        path=str(photo), kind="image", file_id="")])
    out = rt._control_makers("ocr", "please read this", msg)
    assert out.startswith("usage:")
    assert "/ocr fra" in out


def test_handler_ocr_not_a_photo(tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("not an image")
    rt, _adapter, chat = _rig(tmp_path)
    msg = _Msg(chat, media=[SimpleNamespace(
        path=str(note), kind="document", file_id="")])
    out = rt._control_makers("ocr", "", msg)
    assert "not a photo" in out


def test_handler_ocr_empty_text_is_honest(tmp_path):
    def ocr_fn(data, language="eng"):
        return {"text": "   ", "mean_conf": None, "words": 0,
                "language": "eng", "method": "tesseract"}

    photo = tmp_path / "photo.png"
    photo.write_bytes(_text_png("HELLO"))
    svc = _service(tmp_path, ocr_fn=ocr_fn)
    rt, _adapter, chat = _rig(tmp_path, service=svc)
    msg = _Msg(chat, media=[SimpleNamespace(
        path=str(photo), kind="image", file_id="")])
    out = rt._control_makers("ocr", "", msg)
    assert "no readable text" in out


def test_handler_ocr_long_text_is_capped(tmp_path):
    long_text = "word " * 2000  # 10,000 chars

    def ocr_fn(data, language="eng"):
        return {"text": long_text, "mean_conf": 95.0, "words": 2000,
                "language": "eng", "method": "tesseract"}

    photo = tmp_path / "photo.png"
    photo.write_bytes(_text_png("HELLO"))
    svc = _service(tmp_path, ocr_fn=ocr_fn)
    rt, _adapter, chat = _rig(tmp_path, service=svc)
    msg = _Msg(chat, media=[SimpleNamespace(
        path=str(photo), kind="image", file_id="")])
    out = rt._control_makers("ocr", "", msg)
    assert len(out) <= 4100
    assert "9999 characters in total" in out
    # WhatsApp-safe: plain text, no HTML markup anywhere.
    assert "<b>" not in out and "<i>" not in out and "<a " not in out


def test_handler_ocr_low_confidence_warns(tmp_path):
    def ocr_fn(data, language="eng"):
        return {"text": "h3llo w0rld", "mean_conf": 32.0, "words": 2,
                "language": "eng", "method": "tesseract"}

    photo = tmp_path / "photo.png"
    photo.write_bytes(_text_png("HELLO"))
    svc = _service(tmp_path, ocr_fn=ocr_fn)
    rt, _adapter, chat = _rig(tmp_path, service=svc)
    msg = _Msg(chat, media=[SimpleNamespace(
        path=str(photo), kind="image", file_id="")])
    out = rt._control_makers("ocr", "", msg)
    assert out.startswith("h3llo w0rld")
    assert "low confidence" in out


def test_handler_qr_read_still_works(tmp_path):
    def reader(data):
        return {"count": 1, "codes": [
            {"type": "QRCODE", "data": "https://example.com/x"}]}

    photo = tmp_path / "code.png"
    photo.write_bytes(_text_png("HELLO"))
    svc = _service(tmp_path, qr_reader=reader)
    rt, _adapter, chat = _rig(tmp_path, service=svc)
    msg = _Msg(chat, media=[SimpleNamespace(
        path=str(photo), kind="image", file_id="")])
    out = rt._control_makers("qr", "read", msg)
    assert out == ("that picture's code says:\n"
                   "https://example.com/x")
