"""Gapfix173 tests: the AI Clothes Changer as a Devon image tool.

A photo + a prompt ("change the shirt to a black leather jacket")
goes to deepfakemaker.io's FREE API (upload-sign -> PUT -> create
task -> poll) and the edited image comes back into the chat.  The
owner pasted the reference script on 2026-11-27 ("We can make use
of them"); the protocol constants below are transcribed from that
script, never invented.  No key, no login, no second bot, no
Telegraf — the free tier signs its own requests (RSA + AES), and
the result is DELIVERED as a file, never named as a server path
(the /imggen lesson).

Failing-first: on pristine at e1121faf this file does not even
collect (``ModuleNotFoundError`` for ``nomorals.media_edit.clothes``)
— the correct shape for a new-module lane.  The live network is
never hit here: every HTTP hop is faked at the ``urlopen`` seam;
the signing, the round-trip, the honest errors and the delivery
are exercised for real.  The live round-trip against the real
endpoint is still owed after the ship (pull + restart + a real
photo), because this box's sign probe hit an approval gate that
timed out and must not be retried without the owner's go-ahead.
"""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.core.cipher import (
    _decrypt_block,
    _expand_key,
    aes_cbc_encrypt_raw,
)
from nomorals.media_edit import clothes
from nomorals.media_edit.clothes import (
    ClothesChangeError,
    generate_signed_params,
    parse_aspect_suffix,
    sniff_image_type,
)
from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_GROUPS,
    LIST_ONELINERS,
)

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

SIGN_URL = ("https://mrpa-chatpdf.oss-cn-shanghai.aliyuncs.com"
            "/up/abc123.jpg?Content-Type=image%2Fjpeg"
            "&X-Amz-Signature=zzz")
PUBLIC_URL = "https://cdn.deepfakemaker.io/up/abc123.jpg"
RESULT_URL = "https://cdn.deepfakemaker.io/res/out-1.jpg"


# ── fake transport ──────────────────────────────────────────────────

class _FakeResp:
    """A urllib response stand-in with canned bytes + status."""

    def __init__(self, body, status=200):
        self._body = body if isinstance(body, bytes) else body.encode()
        self.status = status

    def read(self):
        return self._body

    def getheader(self, name, default=None):
        return default

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeUrlopen:
    """Stands in for ``urllib.request.urlopen``.  Records every
    request; ``route`` decides the canned answer per test."""

    def __init__(self, route):
        self.calls = []
        self.route = route

    def __call__(self, req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        method = (req.get_method() if hasattr(req, "get_method")
                  else "GET")
        data = getattr(req, "data", None)
        headers = (dict(req.header_items())
                   if hasattr(req, "header_items") else {})
        self.calls.append({"method": method, "url": url,
                           "data": data, "headers": headers})
        return self.route(method, url, data)


def _round_trip_route(polls):
    """The happy path: sign -> PUT -> create -> poll(s) -> download."""
    state = {"polls": 0}

    def route(method, url, data):
        if "upload-sign" in url:
            return _FakeResp(json.dumps(
                {"code": 200, "data": {"url": SIGN_URL}}))
        if "aliyuncs.com" in url:
            assert method == "PUT"
            return _FakeResp(b"", status=200)
        if "qimage/task" in url and method == "POST":
            return _FakeResp(json.dumps(
                {"code": 200, "data": {"task_id": "task-9"}}))
        if "qimage/task" in url and method == "GET":
            state["polls"] += 1
            if state["polls"] <= polls:
                return _FakeResp(json.dumps(
                    {"code": 20011, "data": {"status": "working"}}))
            return _FakeResp(json.dumps(
                {"code": 200,
                 "data": {"generate_url": RESULT_URL}}))
        if "cdn.deepfakemaker.io/res/" in url:
            return _FakeResp(PNG)
        raise AssertionError(f"unexpected request {method} {url}")

    return route


# ── crypto + signing ────────────────────────────────────────────────

class TestSigning:
    def test_aes_cbc_raw_matches_nist_vector(self):
        key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
        iv = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        pt = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
        out = aes_cbc_encrypt_raw(pt, key, iv)
        # Node-style PKCS#7 always pads: one cipher block + the
        # padding block; the first block is the NIST vector.
        assert out[:16].hex() == "7649abac8119b246cee98e9b12e9197d"
        assert len(out) == 32

    def test_aes_cbc_raw_rejects_bad_key_and_iv(self):
        with pytest.raises(ValueError):
            aes_cbc_encrypt_raw(b"x" * 16, b"short", b"\x00" * 16)
        with pytest.raises(ValueError):
            aes_cbc_encrypt_raw(b"x" * 16, b"\x00" * 16, b"short")

    def test_rsa_public_numbers_match_the_pasted_key(self):
        n, e = clothes._rsa_public_numbers(clothes.RSA_PUBLIC_KEY)
        assert n.bit_length() == 1024
        assert e == 65537
        # Pinned head/tail of the modulus, so a transcription
        # slip in the pasted PEM fails here instead of silently
        # signing with the wrong key.
        h = hex(n)[2:]
        assert len(h) == 256
        assert h.startswith("dada83f13197bbd55e1dc36afcac75ad")
        assert h.endswith("4d4f6cb273a3bdd0dbe3089923cc7753")

    def test_pkcs1_pad_shape(self):
        block = clothes._pkcs1_pad(b"0123456789abcdef", 128)
        assert len(block) == 128
        assert block[:2] == b"\x00\x02"
        sep = block.index(b"\x00", 2)
        assert sep >= 10  # PS is at least 8 nonzero bytes
        assert all(b != 0 for b in block[2:sep])
        assert block[sep + 1:] == b"0123456789abcdef"
        with pytest.raises(ValueError):
            clothes._pkcs1_pad(b"x" * 118, 128)

    def test_rsa_encrypt_is_128_bytes_and_randomised(self):
        ct1 = clothes._rsa_encrypt_pkcs1(b"0123456789abcdef")
        ct2 = clothes._rsa_encrypt_pkcs1(b"0123456789abcdef")
        assert len(ct1) == 128 == len(ct2)
        # The padding is randomised: the same plaintext never
        # encrypts the same way twice (textbook RSA would).
        assert ct1 != ct2

    def test_signed_params_shape(self):
        params = generate_signed_params()
        assert params["app_id"] == "ai_df"
        assert params["t"].isdigit()
        uuid.UUID(params["nonce"])
        assert len(base64.b64decode(params["secret_key"])) == 128
        sign = base64.b64decode(params["sign"])
        assert len(sign) % 16 == 0 and len(sign) > 0

    def test_signed_params_sign_decrypts_to_the_plain(self):
        aes_key = b"Ab3dEf6hIj9kLm2n"
        params = generate_signed_params(
            now=1760000000, nonce="11111111-2222-3333-4444-555555555555",
            aes_key=aes_key)
        assert params["t"] == "1760000000"
        ct = base64.b64decode(params["sign"])
        # CBC decrypt with key == IV, the script's own shape.
        rkeys = _expand_key(aes_key)
        prev = aes_key
        plain = bytearray()
        for i in range(0, len(ct), 16):
            block = _decrypt_block(ct[i:i + 16], rkeys)
            plain.extend(a ^ b for a, b in zip(block, prev,
                                               strict=True))
            prev = ct[i:i + 16]
        pad = plain[-1]
        plain = bytes(plain[:-pad])
        secret = base64.b64decode(params["secret_key"])
        assert len(secret) == 128
        assert plain == (
            b"ai_df:NHGNy5YFz7HeFb:1760000000:"
            b"11111111-2222-3333-4444-555555555555:"
            + base64.b64encode(secret))
        # The secret_key decrypts (under the server's private key)
        # to the aes_key — structurally it IS the RSA ciphertext
        # of a 16-byte value, which is all this side can prove.
        assert len(base64.b64decode(params["secret_key"])) == 128

    def test_signed_params_rejects_short_aes_key(self):
        with pytest.raises(ValueError):
            generate_signed_params(aes_key=b"short")


# ── sniffing + grammar ──────────────────────────────────────────────

class TestSniffAndGrammar:
    def test_sniff_image_type(self):
        assert sniff_image_type(JPEG) == "image/jpeg"
        assert sniff_image_type(PNG) == "image/png"
        webp = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"\x00" * 8
        assert sniff_image_type(webp) == "image/webp"
        gif = b"GIF89a" + b"\x00" * 8
        assert sniff_image_type(gif) == "image/gif"
        assert sniff_image_type(b"not an image at all") is None
        assert sniff_image_type(b"") is None

    def test_parse_aspect_suffix(self):
        assert parse_aspect_suffix(
            "change the shirt to leather | 16:9") == (
            "change the shirt to leather", "16:9")
        assert parse_aspect_suffix("red hoodie") == (
            "red hoodie", "1:1")
        assert parse_aspect_suffix("dress | AUTO") == ("dress", "auto")
        assert parse_aspect_suffix("dress | 2:1") == ("dress", "1:1")
        assert parse_aspect_suffix("dress |") == ("dress", "1:1")
        assert parse_aspect_suffix("  ") == ("", "1:1")


# ── round-trip ──────────────────────────────────────────────────────

class TestRoundTrip:
    def test_full_round_trip(self, monkeypatch):
        fake = _FakeUrlopen(_round_trip_route(polls=1))
        monkeypatch.setattr("urllib.request.urlopen", fake)
        out = clothes.clothes_change(
            JPEG, "change the shirt to a black leather jacket",
            sleep_fn=lambda s: None)
        assert out["result_bytes"] == PNG
        assert out["result_url"] == RESULT_URL
        assert out["source_url"] == PUBLIC_URL
        assert out["aspect_ratio"] == "1:1"
        assert out["task_id"] == "task-9"

        methods = [(c["method"], c["url"]) for c in fake.calls]
        assert methods[0][0] == "POST"
        assert "upload-sign" in methods[0][1]
        sign_body = json.loads(fake.calls[0]["data"])
        assert sign_body["filename"].endswith(".jpg")
        assert sign_body["hash"] == hashlib.sha256(JPEG).hexdigest()
        assert methods[1][0] == "PUT"
        assert "aliyuncs.com" in methods[1][1]
        assert fake.calls[1]["data"] == JPEG
        assert (fake.calls[1]["headers"].get("Content-type")
                == "image/jpeg")
        create_body = json.loads(fake.calls[2]["data"])
        assert create_body["image"] == PUBLIC_URL
        assert create_body["prompt"] == (
            "change the shirt to a black leather jacket")
        assert create_body["aspect_ratio"] == "1:1"
        assert len(create_body["user_id"]) == 64
        assert "task_id=task-9" in fake.calls[3]["url"]
        assert fake.calls[3]["url"].count("task_id=task-9") == 1

    def test_poll_waits_through_working_then_returns(self, monkeypatch):
        fake = _FakeUrlopen(_round_trip_route(polls=3))
        monkeypatch.setattr("urllib.request.urlopen", fake)
        out = clothes.clothes_change(
            JPEG, "red hoodie", sleep_fn=lambda s: None)
        assert out["result_bytes"] == PNG
        polls = [c for c in fake.calls
                 if c["method"] == "GET" and "qimage/task" in c["url"]]
        assert len(polls) == 4  # 3 working + 1 done

    def test_aspect_suffix_flows_into_create(self, monkeypatch):
        fake = _FakeUrlopen(_round_trip_route(polls=0))
        monkeypatch.setattr("urllib.request.urlopen", fake)
        clothes.clothes_change(
            JPEG, "evening dress | 9:16", sleep_fn=lambda s: None)
        create_body = json.loads(fake.calls[2]["data"])
        assert create_body["aspect_ratio"] == "9:16"
        assert create_body["prompt"] == "evening dress"

    def test_sign_failure_is_honest(self, monkeypatch):
        def route(method, url, data):
            return _FakeResp(json.dumps(
                {"code": 40001, "msg": "invalid sign"}))
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError) as exc:
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None)
        assert "sign" in str(exc.value).lower()

    def test_sign_missing_url_is_honest(self, monkeypatch):
        def route(method, url, data):
            return _FakeResp(json.dumps(
                {"code": 200, "data": {}}))
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError):
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None)

    def test_put_failure_is_honest(self, monkeypatch):
        def route(method, url, data):
            if "upload-sign" in url:
                return _FakeResp(json.dumps(
                    {"code": 200, "data": {"url": SIGN_URL}}))
            return _FakeResp(b"forbidden", status=403)
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError) as exc:
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None)
        assert "upload" in str(exc.value).lower()

    def test_create_error_carries_the_server_message(self, monkeypatch):
        def route(method, url, data):
            if "upload-sign" in url:
                return _FakeResp(json.dumps(
                    {"code": 200, "data": {"url": SIGN_URL}}))
            if "aliyuncs.com" in url:
                return _FakeResp(b"", status=200)
            return _FakeResp(json.dumps(
                {"code": 20001, "msg": "image rejected"}))
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError) as exc:
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None)
        assert "image rejected" in str(exc.value)

    def test_create_without_task_id_is_honest(self, monkeypatch):
        def route(method, url, data):
            if "upload-sign" in url:
                return _FakeResp(json.dumps(
                    {"code": 200, "data": {"url": SIGN_URL}}))
            if "aliyuncs.com" in url:
                return _FakeResp(b"", status=200)
            return _FakeResp(json.dumps(
                {"code": 200, "data": {}}))
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError):
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None)

    def test_poll_error_is_honest(self, monkeypatch):
        def route(method, url, data):
            if "upload-sign" in url:
                return _FakeResp(json.dumps(
                    {"code": 200, "data": {"url": SIGN_URL}}))
            if "aliyuncs.com" in url:
                return _FakeResp(b"", status=200)
            if "qimage/task" in url and method == "POST":
                return _FakeResp(json.dumps(
                    {"code": 200, "data": {"task_id": "task-9"}}))
            return _FakeResp(json.dumps(
                {"code": 40001, "msg": "task failed"}))
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError) as exc:
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None)
        assert "task failed" in str(exc.value)

    def test_poll_timeout_is_honest(self, monkeypatch):
        def route(method, url, data):
            if "upload-sign" in url:
                return _FakeResp(json.dumps(
                    {"code": 200, "data": {"url": SIGN_URL}}))
            if "aliyuncs.com" in url:
                return _FakeResp(b"", status=200)
            if "qimage/task" in url and method == "POST":
                return _FakeResp(json.dumps(
                    {"code": 200, "data": {"task_id": "task-9"}}))
            return _FakeResp(json.dumps(
                {"code": 20011, "data": {"status": "working"}}))
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError) as exc:
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None,
                poll_attempts=3)
        assert "timed out" in str(exc.value).lower()

    def test_result_download_failure_is_honest(self, monkeypatch):
        def route(method, url, data):
            if "cdn.deepfakemaker.io/res/" in url:
                return _FakeResp(b"gone", status=404)
            return _round_trip_route(polls=0)(method, url, data)
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError):
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None)

    def test_non_image_input_is_refused(self, monkeypatch):
        fake = _FakeUrlopen(_round_trip_route(polls=0))
        monkeypatch.setattr("urllib.request.urlopen", fake)
        with pytest.raises(ClothesChangeError) as exc:
            clothes.clothes_change(
                b"this is not an image", "red hoodie",
                sleep_fn=lambda s: None)
        assert "image" in str(exc.value).lower()
        assert fake.calls == []  # nothing was sent anywhere

    def test_empty_prompt_is_refused(self, monkeypatch):
        fake = _FakeUrlopen(_round_trip_route(polls=0))
        monkeypatch.setattr("urllib.request.urlopen", fake)
        with pytest.raises(ClothesChangeError):
            clothes.clothes_change(JPEG, "   ", sleep_fn=lambda s: None)
        assert fake.calls == []

    def test_network_failure_is_honest_not_fake_success(
            self, monkeypatch):
        import urllib.error

        def route(method, url, data):
            raise urllib.error.URLError("connection refused")
        monkeypatch.setattr(
            "urllib.request.urlopen", _FakeUrlopen(route))
        with pytest.raises(ClothesChangeError) as exc:
            clothes.clothes_change(
                JPEG, "red hoodie", sleep_fn=lambda s: None)
        assert "connection refused" in str(exc.value)


# ── command ─────────────────────────────────────────────────────────

class _FakeGateway:
    def __init__(self):
        self.sent = []

    def send_file(self, platform, chat_ref, path, caption="",
                  kind=""):
        self.sent.append({"platform": platform,
                          "chat_ref": chat_ref, "path": path,
                          "caption": caption, "kind": kind})
        return {"ok": True}


def _mixin(tmp_path):
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    class T(RuntimeMediaMixin):
        @staticmethod
        def _ref_from_key(key):
            from nomorals.social.chat.base import ChatRef

            plat, _, cid = key.partition(":")
            return ChatRef(platform=plat or "local",
                           chat_id=cid or key)

    m = T()
    m.context = SimpleNamespace(
        settings=SimpleNamespace(
            resolve=lambda rel: str(tmp_path / rel)))
    m.gateway = _FakeGateway()
    return m


def _photo_msg(tmp_path, name="photo.jpg"):
    p = tmp_path / name
    p.write_bytes(JPEG)
    media = SimpleNamespace(kind="image", path=str(p))
    return SimpleNamespace(media=[media], meta={},
                           chat=SimpleNamespace(platform="telegram-bot",
                                                key="telegram-bot:1"))


class TestOutfitCommand:
    def test_delivers_the_file_never_a_path_in_text(
            self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            clothes, "clothes_change",
            lambda *a, **k: {"result_bytes": PNG,
                             "result_url": RESULT_URL,
                             "source_url": PUBLIC_URL,
                             "aspect_ratio": "1:1",
                             "task_id": "task-9"})
        m = _mixin(tmp_path)
        out = m._control_outfit(
            "change the shirt to a black leather jacket",
            chat_key="telegram-bot:1",
            message=_photo_msg(tmp_path))
        sent = m.gateway.sent
        assert len(sent) == 1
        assert sent[0]["kind"] == "image"
        assert sent[0]["platform"] == "telegram-bot"
        assert sent[0]["chat_ref"] == "telegram-bot:1"
        saved = Path(sent[0]["path"])
        assert saved.exists()
        assert saved.read_bytes() == PNG
        assert str(saved) not in out
        assert "leather jacket" in out

    def test_replied_photo_is_the_source(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            clothes, "clothes_change",
            lambda *a, **k: {"result_bytes": PNG,
                             "result_url": RESULT_URL,
                             "source_url": PUBLIC_URL,
                             "aspect_ratio": "1:1",
                             "task_id": "task-9"})
        p = tmp_path / "replied.jpg"
        p.write_bytes(JPEG)
        msg = SimpleNamespace(
            media=[], meta={"replied_media_local": {"path": str(p)}},
            chat=SimpleNamespace(platform="telegram-bot",
                                 key="telegram-bot:1"))
        m = _mixin(tmp_path)
        out = m._control_outfit("red hoodie", chat_key="telegram-bot:1",
                                message=msg)
        assert len(m.gateway.sent) == 1
        assert "red hoodie" in out

    def test_no_photo_is_usage_not_a_crash(self, tmp_path):
        m = _mixin(tmp_path)
        msg = SimpleNamespace(media=[], meta={},
                              chat=SimpleNamespace(
                                  platform="telegram-bot",
                                  key="telegram-bot:1"))
        out = m._control_outfit("red hoodie", chat_key="telegram-bot:1",
                                message=msg)
        assert "photo" in out.lower()
        assert m.gateway.sent == []

    def test_no_prompt_is_usage(self, tmp_path):
        m = _mixin(tmp_path)
        out = m._control_outfit("   ", chat_key="telegram-bot:1",
                                message=_photo_msg(tmp_path))
        assert "outfit" in out.lower()
        assert m.gateway.sent == []

    def test_api_error_is_honest_and_sends_nothing(
            self, tmp_path, monkeypatch):
        def boom(*a, **k):
            raise ClothesChangeError("the service said no")
        monkeypatch.setattr(clothes, "clothes_change", boom)
        m = _mixin(tmp_path)
        out = m._control_outfit("red hoodie", chat_key="telegram-bot:1",
                                message=_photo_msg(tmp_path))
        assert "the service said no" in out
        assert m.gateway.sent == []

    def test_no_chat_key_returns_the_saved_path(self, tmp_path,
                                                monkeypatch):
        monkeypatch.setattr(
            clothes, "clothes_change",
            lambda *a, **k: {"result_bytes": PNG,
                             "result_url": RESULT_URL,
                             "source_url": PUBLIC_URL,
                             "aspect_ratio": "1:1",
                             "task_id": "task-9"})
        m = _mixin(tmp_path)
        out = m._control_outfit("red hoodie",
                                message=_photo_msg(tmp_path))
        assert Path(out).exists()
        assert Path(out).read_bytes() == PNG


# ── registration ────────────────────────────────────────────────────

class TestRegistration:
    def test_outfit_registered_like_imggen(self):
        from nomorals.social.chat.control import _HELP_GROUPS

        assert "outfit" in CONTROL_COMMANDS
        assert CONTROL_COMMANDS["outfit"] == CONTROL_COMMANDS["imggen"]
        assert "outfit" in COMMAND_DETAILS
        assert "outfit" in LIST_ONELINERS
        # LIST_GROUPS' media group is the long-named one; the
        # help menu's own list is _HELP_GROUPS' "media system".
        media = next(v for k, v in LIST_GROUPS
                     if k.startswith("media system"))
        assert "outfit" in media
        assert media.index("outfit") == media.index("imggen") + 1
        help_media = dict(_HELP_GROUPS)["media system"]
        assert "outfit" in help_media
        assert (help_media.index("outfit")
                == help_media.index("imggen") + 1)

    def test_help_entry_names_photo_and_prompt(self):
        what = COMMAND_DETAILS["outfit"]["what"]
        usage = COMMAND_DETAILS["outfit"]["usage"]
        assert "photo" in what.lower()
        assert "/outfit" in usage
