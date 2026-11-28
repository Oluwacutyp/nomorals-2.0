"""AI clothes changer — a photo + a prompt -> an edited photo back.

The owner pasted a standalone Telegram clothes-changer script on
2026-11-27 ("We can make use of them").  This is that capability
ported into Devon as an IMAGE TOOL: no second bot, no Telegraf, no
one else's branding, no channel link, no owner tag.  The photo
comes from the chat message itself; the edit is driven by
deepfakemaker.io's FREE API (upload-sign -> PUT -> create task ->
poll).  The protocol constants below are transcribed from the
shared script, never invented — the script is the only reference,
there is no public API documentation for it.

Signing (per the script): every request carries ``app_id``,
``t`` (unix seconds), ``nonce`` (UUID), ``secret_key`` and
``sign``.  ``secret_key`` is the per-request 16-char AES key
RSA-PKCS#1-v1.5-encrypted under the service's 1024-bit public key
and base64'd; ``sign`` is ``"ai_df:<salt>:<t>:<nonce>:<secret_key>"``
AES-128-CBC-encrypted with key == IV == that same AES key and
base64'd.  No login, no API key, no account: the free tier signs
its own requests.  The whole scheme is pure stdlib + the repo's
own pure-Python AES (``nomorals.core.cipher``) — no ``cryptography``
package, no OpenSSL shell-out (the box is Windows).

Every failure is a :class:`ClothesChangeError` naming the step
and the server's own message — never a faked edit, never a
silent success.  The transport is stdlib ``urllib`` (the house
pattern in this package) with the script's retry shape
(4 attempts, backoff); every HTTP hop is patchable at the
``urlopen`` seam, exactly how the comfy tests fake theirs.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from ..core.cipher import aes_cbc_encrypt_raw

__all__ = [
    "ClothesChangeError",
    "API_BASE",
    "APP_ID",
    "ASPECT_RATIOS",
    "DEFAULT_ASPECT",
    "generate_user_id",
    "generate_signed_params",
    "sniff_image_type",
    "parse_aspect_suffix",
    "upload_image",
    "create_task",
    "poll_task",
    "download_result",
    "clothes_change",
]

API_BASE = "https://apiv1.deepfakemaker.io/api"
APP_ID = "ai_df"
SIGN_SALT = "NHGNy5YFz7HeFb"

# The service's RSA public key, transcribed verbatim from the
# owner's shared script (the only place it is published).  It is
# a protocol constant, not a secret: it encrypts, it never
# decrypts, and the script itself ships it in the open.
RSA_PUBLIC_KEY = """-----BEGIN PUBLIC KEY-----
MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDa2oPxMZe71V4dw2r8rHWt59gH
W5INRmlhepe6GUanrHykqKdlIB4kcJiu8dHC/FJeppOXVoKz82pvwZCmSUrF/1yr
rnmUDjqUefDu8myjhcbio6CnG5TtQfwN2pz3g6yHkLgp8cFfyPSWwyOCMMMsTU9s
snOjvdDb4wiZI8x3UwIDAQAB
-----END PUBLIC KEY-----"""

DEFAULT_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/128.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://deepfakemaker.io",
    "Referer": "https://deepfakemaker.io/ai-clothes-changer/",
}

ASPECT_RATIOS = ("1:1", "16:9", "9:16", "4:3", "3:4", "auto")
DEFAULT_ASPECT = "1:1"

POLL_ATTEMPTS = 60
POLL_INTERVAL = 1.5
_REQUEST_ATTEMPTS = 4
_OK_CODES = (200, 20000)
_WORKING_CODES = (20011, 200, 20000)

#: The per-request headers the script sends on every call.
_REQUEST_HEADERS = dict(DEFAULT_HEADERS)


class ClothesChangeError(Exception):
    """The clothes change did not go through — the step, the
    server's own message when it gave one, and nothing faked."""


# ── signing ─────────────────────────────────────────────────────────

def generate_user_id() -> str:
    """The script's anonymous per-job id: sha256 of 16 random
    bytes (hex) + the current millisecond clock."""
    return hashlib.sha256(
        (secrets.token_hex(16) + str(int(time.time() * 1000))).encode()
    ).hexdigest()


def _der_len(buf: bytes, i: int) -> tuple[int, int]:
    first = buf[i]
    i += 1
    if first & 0x80 == 0:
        return first, i
    n = first & 0x7F
    return int.from_bytes(buf[i:i + n], "big"), i + n


def _der_read(buf: bytes, i: int) -> tuple[int, bytes, int]:
    tag = buf[i]
    i += 1
    ln, i = _der_len(buf, i)
    return tag, buf[i:i + ln], i + ln


def _rsa_public_numbers(pem: str) -> tuple[int, int]:
    """(modulus, exponent) out of a PEM SubjectPublicKeyInfo."""
    b64 = "".join(
        line.strip() for line in pem.splitlines()
        if line.strip() and "BEGIN" not in line and "END" not in line)
    der = base64.b64decode(b64)
    _, seq, _ = _der_read(der, 0)
    _, _alg, j = _der_read(seq, 0)
    _, bitstr, _ = _der_read(seq, j)
    _, inner, _ = _der_read(bitstr[1:], 0)
    _, mod_b, k = _der_read(inner, 0)
    _, exp_b, _ = _der_read(inner, k)
    return int.from_bytes(mod_b, "big"), int.from_bytes(exp_b, "big")


def _pkcs1_pad(data: bytes, k: int) -> bytes:
    """The PKCS#1 v1.5 encryption block: ``00 02 PS 00 data``
    with PS at least 8 nonzero random bytes.  Kept separate so
    the padding itself is unit-testable — the ciphertext of an
    RSA encryption is random-looking and proves nothing on its
    own."""
    if len(data) > k - 11:
        raise ValueError("data too long for the RSA key")
    ps = bytes(secrets.randbelow(255) + 1
               for _ in range(k - len(data) - 3))
    return b"\x00\x02" + ps + b"\x00" + data


def _rsa_encrypt_pkcs1(data: bytes) -> bytes:
    """RSA PKCS#1 v1.5 encryption under the service's public key.
    Pure Python: parse the PEM, pad, ``pow``.  No library needed
    for a public-key-only operation."""
    n, e = _rsa_public_numbers(RSA_PUBLIC_KEY)
    k = (n.bit_length() + 7) // 8
    block = _pkcs1_pad(data, k)
    return pow(int.from_bytes(block, "big"), e, n).to_bytes(k, "big")


def generate_signed_params(*, now=None, nonce=None,
                           aes_key=None) -> dict:
    """The signed query params every API call carries.

    ``now`` / ``nonce`` / ``aes_key`` are injectable so tests can
    pin the whole scheme; production leaves them random.  The
    AES key is 16 random alphanumerics, exactly the script's
    alphabet; the sign is the ``app_id:salt:t:nonce:secret_key``
    line AES-128-CBC-encrypted with key == IV == that key.
    """
    t = str(int(now if now is not None else time.time()))
    nonce = str(nonce if nonce is not None else uuid.uuid4())
    if aes_key is None:
        alphabet = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                    "abcdefghijklmnopqrstuvwxyz0123456789")
        aes_key = "".join(
            secrets.choice(alphabet) for _ in range(16)).encode()
    if len(aes_key) != 16:
        raise ValueError("the signing AES key must be 16 bytes")
    secret_key = base64.b64encode(
        _rsa_encrypt_pkcs1(aes_key)).decode()
    plain = ":".join([APP_ID, SIGN_SALT, t, nonce, secret_key])
    sign = base64.b64encode(
        aes_cbc_encrypt_raw(plain.encode(), aes_key, aes_key)).decode()
    return {"app_id": APP_ID, "t": t, "nonce": nonce,
            "sign": sign, "secret_key": secret_key}


def _signed_url(path: str) -> str:
    return f"{API_BASE}{path}?{urllib.parse.urlencode(generate_signed_params())}"


# ── sniffing + grammar ──────────────────────────────────────────────

def sniff_image_type(data: bytes) -> str | None:
    """Content type from the magic bytes — the script's own
    sniffing table.  ``None`` when the bytes are not a picture
    the service takes."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "image/heic"
    return None


def _extension_for(content_type: str) -> str:
    return {"image/jpeg": ".jpg", "image/png": ".png",
            "image/webp": ".webp", "image/gif": ".gif",
            "image/heic": ".heic"}.get(content_type, ".jpg")


def parse_aspect_suffix(prompt: str) -> tuple[str, str]:
    """Split the script's ``| <aspect>`` suffix off a prompt:
    ``"evening dress | 16:9"`` -> ``("evening dress", "16:9")``.
    An unknown or missing aspect falls back to the 1:1 default —
    the prompt itself is never refused over a bad aspect."""
    text = (prompt or "").strip()
    if "|" not in text:
        return text, DEFAULT_ASPECT
    head, _, tail = text.rpartition("|")
    aspect = tail.strip().lower()
    if aspect not in ASPECT_RATIOS:
        return head.strip(), DEFAULT_ASPECT
    return head.strip(), aspect


# ── transport ───────────────────────────────────────────────────────

def _http(method: str, url: str, data: bytes | None = None,
          headers: dict | None = None, timeout: float = 30,
          sleep_fn=time.sleep) -> tuple[int, bytes]:
    """One HTTP hop with the script's retry shape: 4 attempts,
    backoff, 4xx answers are final (the server spoke), 5xx and
    transport errors retry.  Returns ``(status, body)``; the
    final failure is a :class:`ClothesChangeError` naming the
    reason, never a silent empty answer."""
    hdrs = dict(_REQUEST_HEADERS)
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs,
                                 method=method)
    last: Exception | None = None
    for attempt in range(_REQUEST_ATTEMPTS):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(resp.status), resp.read()
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
            except Exception:  # noqa: BLE001 - best effort only
                body = b""
            if exc.code < 500:
                return int(exc.code), body
            last = exc
        except urllib.error.URLError as exc:
            last = exc
        if attempt < _REQUEST_ATTEMPTS - 1:
            sleep_fn(0.5 * (2 ** attempt))
    raise ClothesChangeError(
        f"the clothes service could not be reached ({last})")


def _http_json(method: str, url: str, payload: dict | None = None,
               timeout: float = 30,
               sleep_fn=time.sleep) -> dict:
    """POST/GET a JSON body, parse the JSON answer.  A non-JSON
    answer is a service failure, not an empty dict."""
    body = None
    headers = {}
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    status, raw = _http(method, url, data=body, headers=headers,
                        timeout=timeout, sleep_fn=sleep_fn)
    try:
        parsed = json.loads(raw.decode())
    except Exception as exc:
        raise ClothesChangeError(
            f"the clothes service answered HTTP {status} with "
            f"unreadable JSON ({exc})") from exc
    if not isinstance(parsed, dict):
        raise ClothesChangeError(
            f"the clothes service answered HTTP {status} with a "
            f"non-object body")
    return parsed


def _server_message(payload: dict) -> str:
    msg = payload.get("msg")
    if isinstance(msg, dict):
        msg = msg.get("en") or msg.get("message") or ""
    return str(msg or "").strip()


def _require_ok(payload: dict, step: str) -> dict:
    """The service's success codes are 200 and 20000, per the
    script.  Anything else fails with the server's own message."""
    code = payload.get("code")
    if code in _OK_CODES:
        data = payload.get("data")
        return data if isinstance(data, dict) else {}
    msg = _server_message(payload)
    raise ClothesChangeError(
        f"the {step} step failed"
        + (f" (code {code}: {msg})" if msg else f" (code {code})"))


# ── the round-trip ──────────────────────────────────────────────────

def upload_image(image_bytes: bytes, *, filename: str | None = None,
                 content_type: str | None = None,
                 timeout: float = 30,
                 sleep_fn=time.sleep) -> str:
    """Upload-sign, then PUT, then the public CDN URL.

    The sign call takes the sha256 of the bytes and a filename;
    the PUT goes to the signed URL with the content type the
    signed URL names (or the sniffed one); the public URL is the
    PUT URL minus its query, on the CDN host — exactly the
    script's transform."""
    ctype = content_type or sniff_image_type(image_bytes)
    if ctype is None:
        raise ClothesChangeError(
            "that file is not an image I recognise "
            "(PNG, JPEG, WebP, GIF or HEIC)")
    name = filename or ("photo" + _extension_for(ctype))
    digest = hashlib.sha256(image_bytes).hexdigest()
    payload = _http_json(
        "POST", _signed_url("/user/v2/upload-sign"),
        {"filename": name, "hash": digest},
        timeout=timeout, sleep_fn=sleep_fn)
    data = _require_ok(payload, "upload-sign")
    signed = str(data.get("url") or "").strip()
    if not signed:
        raise ClothesChangeError(
            "the upload-sign step gave no upload URL")
    parsed = urllib.parse.urlparse(signed)
    query = urllib.parse.parse_qs(parsed.query)
    put_ctype = query.get("Content-Type", [ctype])[0]
    status, _ = _http("PUT", signed, data=image_bytes,
                      headers={"Content-Type": put_ctype},
                      timeout=timeout, sleep_fn=sleep_fn)
    if status != 200:
        raise ClothesChangeError(
            f"the upload (PUT) failed with HTTP {status}")
    host = parsed.hostname or ""
    if host.startswith("mrpa-chatpdf.oss-") and host.endswith(
            ".aliyuncs.com"):
        public = parsed._replace(
            netloc="cdn.deepfakemaker.io", query="",
            fragment="").geturl()
    else:
        public = parsed._replace(query="", fragment="").geturl()
    return public


def create_task(image_url: str, prompt: str, user_id: str,
                aspect_ratio: str = DEFAULT_ASPECT,
                timeout: float = 30,
                sleep_fn=time.sleep) -> str:
    """Create the free edit task.  Returns the task id."""
    payload = _http_json(
        "POST", _signed_url("/vmodel/v1/free/qimage/task"),
        {"image": image_url, "prompt": prompt,
         "user_id": user_id, "aspect_ratio": aspect_ratio},
        timeout=timeout, sleep_fn=sleep_fn)
    data = _require_ok(payload, "task create")
    task_id = (data.get("task_id") or data.get("taskId")
               or data.get("id"))
    if not task_id:
        raise ClothesChangeError(
            "the task create step gave no task id")
    return str(task_id)


def _pick_result_url(data: dict) -> str:
    """The result URL, wherever the service put it — the script's
    own pick order."""
    for key in ("generate_url", "result_url", "face_swap_url",
                "image_url"):
        value = data.get(key)
        if value:
            return str(value)
    for key in ("output", "url"):
        value = data.get(key)
        if isinstance(value, list) and value and value[0]:
            return str(value[0])
        if isinstance(value, str) and value:
            return value
    return ""


def poll_task(task_id: str, user_id: str, *,
              attempts: int = POLL_ATTEMPTS,
              interval: float = POLL_INTERVAL,
              sleep_fn=time.sleep, on_progress=None,
              timeout: float = 30) -> str:
    """Poll until the task lands.  Returns the result URL.

    Codes 20011/200/20000 with no result URL yet mean "still
    working"; anything else fails with the server's message.
    ``on_progress`` hears ``(poll_number, attempts)`` each time
    the task is still working."""
    for n in range(1, attempts + 1):
        query = urllib.parse.urlencode(
            {"task_id": task_id, "user_id": user_id})
        payload = _http_json(
            "GET",
            f"{_signed_url('/vmodel/v1/free/qimage/task')}&{query}",
            timeout=timeout, sleep_fn=sleep_fn)
        code = payload.get("code")
        if code in _WORKING_CODES:
            data = payload.get("data")
            data = data if isinstance(data, dict) else {}
            result = _pick_result_url(data)
            if result:
                return result
            if on_progress is not None:
                on_progress(n, attempts)
            if n < attempts:
                sleep_fn(interval)
            continue
        msg = _server_message(payload)
        raise ClothesChangeError(
            "the edit task failed"
            + (f" (code {code}: {msg})" if msg else f" (code {code})"))
    raise ClothesChangeError(
        f"the edit task timed out after {attempts} polls "
        f"({attempts * interval:.0f}s) — the service never finished it")


def download_result(result_url: str, timeout: float = 120,
                    sleep_fn=time.sleep) -> bytes:
    """Fetch the finished image bytes off the CDN."""
    status, body = _http("GET", result_url, timeout=timeout,
                         sleep_fn=sleep_fn)
    if status != 200:
        raise ClothesChangeError(
            f"the finished image could not be downloaded "
            f"(HTTP {status})")
    if not body:
        raise ClothesChangeError(
            "the finished image downloaded as zero bytes")
    return body


def clothes_change(image_bytes: bytes, prompt: str, *,
                   filename: str | None = None,
                   content_type: str | None = None,
                   aspect_ratio: str | None = None,
                   user_id: str | None = None,
                   on_progress=None, sleep_fn=time.sleep,
                   poll_attempts: int = POLL_ATTEMPTS,
                   request_timeout: float = 30) -> dict:
    """The full round-trip: sign -> upload -> create -> poll ->
    download.  Returns ``result_bytes`` (the edited image),
    ``result_url``, ``source_url`` (the uploaded photo's public
    URL), ``aspect_ratio``, ``task_id`` and ``user_id``.

    ``aspect_ratio`` defaults to the prompt's ``| <aspect>``
    suffix, else 1:1.  No key, no login: the free tier signs its
    own requests.  Every failure raises
    :class:`ClothesChangeError` with the step and the reason."""
    text, aspect = parse_aspect_suffix(prompt)
    if aspect_ratio is not None:
        aspect = (aspect_ratio.strip().lower()
                  if aspect_ratio.strip().lower() in ASPECT_RATIOS
                  else DEFAULT_ASPECT)
    if not text:
        raise ClothesChangeError(
            "say what to change — /outfit <what to change> "
            "on a photo")
    ctype = content_type or sniff_image_type(image_bytes)
    if ctype is None:
        raise ClothesChangeError(
            "that file is not an image I recognise "
            "(PNG, JPEG, WebP, GIF or HEIC)")
    who = user_id or generate_user_id()
    source_url = upload_image(
        image_bytes, filename=filename, content_type=ctype,
        timeout=request_timeout, sleep_fn=sleep_fn)
    task_id = create_task(
        source_url, text, who, aspect,
        timeout=request_timeout, sleep_fn=sleep_fn)
    result_url = poll_task(
        task_id, who, attempts=poll_attempts,
        sleep_fn=sleep_fn, on_progress=on_progress,
        timeout=request_timeout)
    result_bytes = download_result(
        result_url, timeout=120, sleep_fn=sleep_fn)
    return {"result_bytes": result_bytes,
            "result_url": result_url,
            "source_url": source_url,
            "aspect_ratio": aspect,
            "task_id": task_id,
            "user_id": who}
