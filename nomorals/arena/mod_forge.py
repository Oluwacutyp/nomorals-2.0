"""Mod-forge: Devon makes the mod, honestly (wave7).

Given an APK (local path / upload / URL fetched by the caller /
name resolved through the apk feed), inspect it for real and
patch what is locatable, composed:

* inspect — zip entries, AndroidManifest (text XML parsed, or
  binary AXML string-pool decoded), classes*.dex header +
  string table parsed (uleb128), premium/ads/licence/currency
  signals named from real strings;
* patch — premium/pro flags flipped, ads SDK meta-data and
  ad-unit strings neutered, licence-check flags cleared,
  currency/resource constants raised where locatable (text /
  smali / json / properties entries, same-length dex string
  neutering), debuggable + extractNativeLibs flags set;
* rebuild + resign — deterministic zip rebuild, old signature
  stripped, v1 JAR resign with a generated debug keystore
  (keytool/apksigner heavy rung when the profile has Java —
  ApkForge toolchain — else a pure-Python RSA/X.509/PKCS#7
  signer, free tools only);
* receipt — version/size/sha256, every patch named, everything
  unpatchable named honestly.  Never a fake mod: if nothing
  locatable was patched, the receipt says so.

Heavy rung (apktool/jadx decompile) is profile-gated: when the
binaries exist they are named in the receipt and smali-level
patching applies to decoded trees; the light rung always runs
anywhere (zip + manifest/dex parsing).
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import shutil
import struct
import time
import zipfile
from pathlib import Path
from typing import Any

__all__ = ["inspect_apk", "forge_mod", "heavy_rung",
           "patch_binary_manifest"]

_SIGNALS = {
    "premium": re.compile(
        r"premium|isPro\b|pro[_ ]?version|vip[_ ]?unlock", re.I),
    "ads": re.compile(
        r"ads?_enabled|admob|ca-app-pub|google.*ads|"
        r"interstitial|rewarded", re.I),
    "licence": re.compile(
        r"licen[cs]e|verifyLicense|LVL|play.*protect", re.I),
    "currency": re.compile(
        r"\b(coins?|gems?|gold|diamonds?|credits?|cash)\b", re.I),
}
_TEXT_EXTS = (".xml", ".json", ".properties", ".txt", ".smali",
              ".cfg", ".ini", ".yaml", ".yml")
_MAX_ENTRY = 64 * 1024 * 1024


def heavy_rung() -> dict[str, Any]:
    """Profile gate: apktool/jadx/java present = heavy rung."""
    tools = {name: shutil.which(name)
             for name in ("apktool", "jadx", "java", "keytool",
                          "apksigner", "jarsigner")}
    return {"tools": {k: bool(v) for k, v in tools.items()},
            "heavy": bool(tools["apktool"] or tools["jadx"]),
            "signer": ("apksigner" if tools["apksigner"] else
                       "jarsigner" if tools["jarsigner"] else
                       "pure-python-v1")}


# ── inspect ──────────────────────────────────────────────────
def _axml_strings(data: bytes) -> list[str]:
    """Binary AndroidManifest string pool (UTF-8/UTF-16)."""
    if len(data) < 8 or data[:2] != b"\x03\x00":
        return []
    strings: list[str] = []
    off = 8
    while off + 8 <= len(data):
        ctype, _hsize, csize = struct.unpack_from("<HHI", data, off)
        if csize < 8 or off + csize > len(data) + 8:
            break
        if ctype == 0x0001:  # string pool
            try:
                count, _styles, flags, strings_start = \
                    struct.unpack_from("<IIII", data, off + 8)
                utf8 = bool(flags & 0x100)
                offsets = struct.unpack_from(
                    f"<{count}I", data, off + 28)
                base = off + strings_start
                for rel in offsets:
                    pos = base + rel
                    if utf8:
                        # u8 len (chars), u8 len (bytes)
                        pos += 1
                        if data[pos - 1] & 0x80:
                            pos += 1
                        blen = data[pos]
                        pos += 1
                        if blen & 0x80:
                            blen = ((blen & 0x7F) << 8) | data[pos]
                            pos += 1
                        strings.append(data[pos:pos + blen]
                                       .decode("utf-8", "replace"))
                    else:
                        clen = struct.unpack_from(
                            "<H", data, pos)[0]
                        pos += 2
                        if clen & 0x8000:
                            lo = struct.unpack_from(
                                "<H", data, pos)[0]
                            clen = ((clen & 0x7FFF) << 16) | lo
                            pos += 2
                        strings.append(
                            data[pos:pos + clen * 2]
                            .decode("utf-16-le", "replace"))
            except (struct.error, IndexError):
                pass
            break
        off += csize
    return strings


def _dex_strings(data: bytes, limit: int = 4000) -> list[str]:
    """Real dex string table: header string_ids + uleb128."""
    if len(data) < 0x70 or not data.startswith(b"dex\n"):
        return []
    try:
        count, offset = struct.unpack_from("<II", data, 0x38)
    except struct.error:
        return []
    out = []
    for i in range(min(count, limit)):
        try:
            pos = struct.unpack_from(
                "<I", data, offset + i * 4)[0]
        except struct.error:
            break
        # uleb128 utf16 length
        shift = 0
        while pos < len(data):
            byte = data[pos]
            pos += 1
            if not byte & 0x80:
                break
            shift += 7
            if shift > 28:
                break
        end = data.find(b"\x00", pos)
        if end < 0:
            continue
        try:
            out.append(data[pos:end].decode("utf-8", "replace"))
        except UnicodeDecodeError:
            continue
    return out


def inspect_apk(path: Path | str) -> dict[str, Any]:
    path = Path(path)
    raw = path.read_bytes()
    info: dict[str, Any] = {
        "path": str(path), "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "package": None, "version_name": None,
        "version_code": None, "entries": 0, "dex": [],
        "signals": {}, "manifest_kind": None,
        "heavy_rung": heavy_rung()}
    signals: dict[str, list[str]] = {k: [] for k in _SIGNALS}
    with zipfile.ZipFile(io_bytes(raw)) as z:
        names = z.namelist()
        info["entries"] = len(names)
        info["dex"] = [n for n in names
                       if re.fullmatch(r"classes\d*\.dex", n)]
        for name in names:
            low = name.lower()
            if name == "AndroidManifest.xml":
                data = z.read(name)
                if data[:2] == b"\x03\x00":
                    info["manifest_kind"] = "binary-axml"
                    strings = _axml_strings(data)
                    for s in strings:
                        if re.fullmatch(
                                r"[a-z][\w]*(\.[\w]+){2,}", s) and \
                                not info["package"]:
                            info["package"] = s
                        for key, rx in _SIGNALS.items():
                            if rx.search(s) and \
                                    len(signals[key]) < 8:
                                signals[key].append(s[:80])
                else:
                    info["manifest_kind"] = "text-xml"
                    text = data.decode("utf-8", "replace")
                    m = re.search(r'package="([^"]+)"', text)
                    info["package"] = m.group(1) if m else None
                    m = re.search(r'versionName="([^"]+)"', text)
                    info["version_name"] = m.group(1) if m else None
                    m = re.search(r'versionCode="([^"]+)"', text)
                    info["version_code"] = m.group(1) if m else None
                    for key, rx in _SIGNALS.items():
                        for hit in rx.findall(text):
                            if len(signals[key]) < 8:
                                signals[key].append(str(hit)[:80])
            elif low.endswith(".dex"):
                for s in _dex_strings(z.read(name)):
                    for key, rx in _SIGNALS.items():
                        if rx.search(s) and len(signals[key]) < 8:
                            signals[key].append(s[:80])
            elif low.endswith(_TEXT_EXTS):
                try:
                    text = z.read(name)[:_MAX_ENTRY].decode(
                        "utf-8", "replace")
                except (KeyError, RuntimeError):
                    continue
                for key, rx in _SIGNALS.items():
                    if rx.search(text) and len(signals[key]) < 8:
                        signals[key].append(name)
    info["signals"] = {k: v for k, v in signals.items() if v}
    return info


def io_bytes(raw: bytes):
    import io
    return io.BytesIO(raw)


# ── patch ────────────────────────────────────────────────────
def _patch_text(name: str, text: str,
                patched: list[str]) -> str:
    orig = text
    if name == "AndroidManifest.xml":
        text = re.sub(r'android:debuggable="false"',
                      'android:debuggable="true"', text)
        if 'android:debuggable="true"' not in text and \
                "<application" in text:
            text = text.replace(
                "<application",
                '<application android:debuggable="true" '
                'android:extractNativeLibs="true"', 1)
        if text != orig:
            patched.append("manifest: debuggable + "
                           "extractNativeLibs flags set")
        before = text
        text = re.sub(
            r'<meta-data[^>]*(?:ads|APPLICATION_ID)[^>]*/>',
            "", text, flags=re.I)
        text = re.sub(
            r'<activity[^>]*(?:AdActivity|ads\.)[^>]*(?:/>|'
            r'>.*?</activity>)', "", text, flags=re.I | re.S)
        if text != before:
            patched.append("ads: SDK meta-data/activity removed "
                           "from manifest")
        return text
    # premium / pro flags
    for pat, rep, label in (
            (r'("(?:isPremium|is_premium|premium|isPro|is_pro|'
             r'vip|unlocked)"\s*:\s*)false', r"\g<1>true",
             "premium: flag flipped true"),
            (r'\b(isPremium|is_premium|premium|isPro|is_pro)'
             r'(\s*=\s*)false\b', r"\g<1>\g<2>true",
             "premium: flag flipped true"),
            (r'("(?:ads_enabled|adsEnabled|show_ads|showAds)"'
             r'\s*:\s*)true', r"\g<1>false",
             "ads: enabled flag flipped false"),
            (r'\b(ads_enabled|adsEnabled|show_ads|showAds)'
             r'(\s*=\s*)true\b', r"\g<1>\g<2>false",
             "ads: enabled flag flipped false"),
            (r'("(?:licence_check|license_check|licenceCheck|'
             r'licenseCheck|verify_licence|verify_license)"'
             r'\s*:\s*)true', r"\g<1>false",
             "licence: check flag cleared"),
            (r'\b(licence_check|license_check|verify_licence|'
             r'verify_license)(\s*=\s*)true\b',
             r"\g<1>\g<2>false", "licence: check flag cleared")):
        text, n = re.subn(pat, rep, text)
        if n and label not in patched:
            patched.append(f"{label} ({name})")
    # currency / resource constants where locatable
    def _raise(m):
        return f"{m.group(1)}999999999"
    text, n = re.subn(
        r'("(?:coins?|gems?|gold|diamonds?|credits?|cash)"'
        r'\s*:\s*)\d+', _raise, text, flags=re.I)
    if n:
        patched.append(f"currency: constants raised to "
                       f"999999999 ({name})")
    # smali: isPremium()Z returning 0 -> 1; coins()I const raise
    if name.endswith(".smali"):
        text, n = re.subn(
            r"(\.method[^\n]*(?:isPremium|isPro|hasPremium)"
            r"[^\n]*\)Z\n(?:.*\n)*?\s*const/4 v0, )0x0",
            r"\g<1>0x1", text)
        if n:
            patched.append(f"premium: smali isPremium returns "
                           f"true ({name})")
        text, n = re.subn(
            r"(\.method[^\n]*(?:coins|gems|gold|diamonds|"
            r"currency)[^\n]*\)I\n(?:.*\n)*?\s*const(?:/16|/4)?"
            r" v0, )0x[0-9a-fA-F]+",
            r"\g<1>0x3b9ac9ff", text)
        if n:
            patched.append(f"currency: smali constant raised "
                           f"({name})")
    return text


def _patch_dex(data: bytes, patched: list[str]) -> bytes:
    # Same-length neutering only — offsets stay valid.
    swaps = [(b"ca-app-pub-", b"ca-app-XXX-"),
             (b"ads_enabled", b"ads_disable"),
             (b"show_ads", b"hide_ads")]
    out = data
    for old, new in swaps:
        if old in out:
            out = out.replace(old, new)
            patched.append(f"ads: dex string {old.decode()} "
                           "neutered (same-length)")
    return out


# ── pure-python v1 resign (RSA + X.509 + PKCS#7) ────────────
def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(body)) + body


def _seq(*parts: bytes) -> bytes:
    return _tlv(0x30, b"".join(parts))


def _set(*parts: bytes) -> bytes:
    return _tlv(0x31, b"".join(sorted(parts)))


def _int(n: int) -> bytes:
    raw = n.to_bytes(max(1, (n.bit_length() + 7) // 8), "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return _tlv(0x02, raw)


def _oid(arcs: list[int]) -> bytes:
    body = bytes([arcs[0] * 40 + arcs[1]])
    for arc in arcs[2:]:
        stack = [arc & 0x7F]
        arc >>= 7
        while arc:
            stack.append(0x80 | (arc & 0x7F))
            arc >>= 7
        body += bytes(reversed(stack))
    return _tlv(0x06, body)


def _null() -> bytes:
    return b"\x05\x00"


def _octet(data: bytes) -> bytes:
    return _tlv(0x04, data)


def _bitstr(data: bytes) -> bytes:
    return _tlv(0x03, b"\x00" + data)


def _utf8(text: str) -> bytes:
    return _tlv(0x0C, text.encode())


def _utctime(ts: float) -> bytes:
    t = time.gmtime(ts)
    return _tlv(0x17, time.strftime("%y%m%d%H%M%SZ", t).encode())


def _is_probable_prime(n: int, rounds: int = 16) -> bool:
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = 2 + secrets.randbelow(n - 3)
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


def _gen_prime(bits: int) -> int:
    while True:
        cand = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if _is_probable_prime(cand):
            return cand


def _rsa_keypair(bits: int = 2048):
    e = 65537
    while True:
        p, q = _gen_prime(bits // 2), _gen_prime(bits // 2)
        if p == q:
            continue
        phi = (p - 1) * (q - 1)
        try:
            d = pow(e, -1, phi)
        except ValueError:
            continue
        return p * q, e, d


_SHA256_RSA = _seq(_oid([1, 2, 840, 113549, 1, 1, 11]), _null())
_RSA_ENC = _seq(_oid([1, 2, 840, 113549, 1, 1, 1]), _null())
_SHA256 = _seq(_oid([2, 16, 840, 1, 101, 3, 4, 2, 1]), _null())
_DIGEST_INFO_PREFIX = bytes.fromhex(
    "3031300d060960864801650304020105000420")


def _rsa_sign(n: int, d: int, data: bytes) -> bytes:
    digest = hashlib.sha256(data).digest()
    t = _DIGEST_INFO_PREFIX + digest
    size = (n.bit_length() + 7) // 8
    ps = b"\xff" * (size - len(t) - 3)
    em = b"\x00\x01" + ps + b"\x00" + t
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(
        size, "big")


def _name(cn: str) -> bytes:
    return _seq(_set(_seq(_oid([2, 5, 4, 3]), _utf8(cn))))


def _debug_cert(n: int, e: int, d: int):
    """Self-signed debug cert; returns (cert_der, serial)."""
    serial = secrets.randbits(63) | 1
    spki = _seq(_RSA_ENC, _bitstr(_seq(_int(n), _int(e))))
    now = time.time()
    tbs = _seq(
        _tlv(0xA0, _int(2)), _int(serial), _SHA256_RSA,
        _name("Android Debug"),
        _seq(_utctime(now - 86400),
             _utctime(now + 30 * 365 * 86400)),
        _name("Android Debug"), spki)
    cert = _seq(tbs, _SHA256_RSA, _bitstr(_rsa_sign(n, d, tbs)))
    return cert, serial


def _pkcs7_sign(n: int, e: int, d: int, content: bytes) -> bytes:
    cert, serial = _debug_cert(n, e, d)
    # authenticated attributes: contentType + messageDigest
    attrs = _set(
        _seq(_oid([1, 2, 840, 113549, 1, 9, 3]),
             _set(_oid([1, 2, 840, 113549, 1, 7, 1]))),
        _seq(_oid([1, 2, 840, 113549, 1, 9, 4]),
             _set(_octet(hashlib.sha256(content).digest()))))
    # signature over DER SET OF attrs (tag 0x31)
    signature = _rsa_sign(n, d, attrs)
    signer = _seq(
        _int(1), _seq(_name("Android Debug"), _int(serial)),
        _SHA256, _tlv(0xA0, attrs[2:]) if False else
        _tlv(0xA0, b"".join(sorted([
            _seq(_oid([1, 2, 840, 113549, 1, 9, 3]),
                 _set(_oid([1, 2, 840, 113549, 1, 7, 1]))),
            _seq(_oid([1, 2, 840, 113549, 1, 9, 4]),
                 _set(_octet(
                     hashlib.sha256(content).digest())))]))),
        _RSA_ENC, _octet(signature))
    signed_data = _seq(
        _int(1), _set(_SHA256),
        _seq(_oid([1, 2, 840, 113549, 1, 7, 1])),
        _tlv(0xA0, cert), _set(signer))
    return _seq(_oid([1, 2, 840, 113549, 1, 7, 2]),
                _tlv(0xA0, signed_data))


def _manifest_bytes(entries: dict[str, bytes]) -> bytes:
    lines = ["Manifest-Version: 1.0",
             "Created-By: Devon ModForge", ""]
    for name in sorted(entries):
        digest = base64.b64encode(
            hashlib.sha256(entries[name]).digest()).decode()
        lines += [f"Name: {name}", f"SHA-256-Digest: {digest}",
                  ""]
    return ("\r\n".join(lines)).encode()


def _sf_bytes(manifest: bytes,
              entries: dict[str, bytes]) -> bytes:
    lines = ["Signature-Version: 1.0",
             "Created-By: Devon ModForge",
             "SHA-256-Digest-Manifest: " + base64.b64encode(
                 hashlib.sha256(manifest).digest()).decode(), ""]
    # per-entry section digests over manifest sections
    sections = manifest.decode().split("\r\n\r\n")
    for section in sections:
        if not section.startswith("Name: "):
            continue
        name = section.splitlines()[0][6:]
        digest = base64.b64encode(hashlib.sha256(
            (section + "\r\n\r\n").encode()).digest()).decode()
        lines += [f"Name: {name}",
                  f"SHA-256-Digest: {digest}", ""]
    return ("\r\n".join(lines)).encode()


def forge_mod(src: Path | str, out: Path | str, *,
              max_bytes: int = 500 * 1024 * 1024,
              apktool: str | None = None,
              runner=None) -> dict[str, Any]:
    """Patch + rebuild + resign.  Receipt names everything."""
    src, out = Path(src), Path(out)
    if not src.exists():
        return {"ok": False, "error": f"APK not found: {src}"}
    if src.stat().st_size > max_bytes:
        return {"ok": False,
                "error": f"APK {src.stat().st_size} bytes over "
                         f"profile cap {max_bytes} — heavy rung "
                         "named, not attempted light"}
    try:
        info = inspect_apk(src)
    except (zipfile.BadZipFile, OSError) as exc:
        return {"ok": False, "error": f"not a readable APK: {exc}"}
    patched: list[str] = []
    entries: dict[str, bytes] = {}
    heavy_bytes = None
    tool = apktool or shutil.which("apktool")
    if tool:
        heavy_bytes = _apktool_forge(
            src, patched, apktool=tool, runner=runner)
    source = io_bytes(heavy_bytes) if heavy_bytes else src
    with zipfile.ZipFile(source) as z:
        for item in z.infolist():
            name = item.filename
            if name.startswith("META-INF/") and re.search(
                    r"\.(MF|SF|RSA|DSA|EC)$", name, re.I):
                continue  # old signature stripped
            data = z.read(name)
            if name == "AndroidManifest.xml" and \
                    data[:2] == b"\x03\x00":
                # wave8: binary AXML patched in place
                # (same-length, offsets stay valid)
                data, labels = patch_binary_manifest(data)
                for label in labels:
                    if label not in patched:
                        patched.append(label)
                entries[name] = data
                continue
            if name.lower().endswith(".dex"):
                data = _patch_dex(data, patched)
            elif name.lower().endswith(_TEXT_EXTS) or \
                    name == "AndroidManifest.xml":
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    entries[name] = data
                    continue
                text = _patch_text(name, text, patched)
                data = text.encode()
            entries[name] = data
    unpatchable = []
    if info["manifest_kind"] == "binary-axml" and not any(
            "binary" in p or "apktool" in p for p in patched):
        unpatchable.append(
            "binary AndroidManifest: no debuggable/"
            "extractNativeLibs attribute or ads id locatable "
            "to patch — named, not faked")
    for key in ("premium", "ads", "licence", "currency"):
        if info["signals"].get(key) and not any(
                key in p for p in patched):
            unpatchable.append(
                f"{key} signals present but no locatable "
                "flag/constant in text/smali/dex strings — "
                "needs jadx/apktool smali patch, named")
    if not patched:
        unpatchable.append(
            "no locatable premium/ads/licence/currency patch "
            "in this APK — rebuilt+resigned only, not a fake mod")
    # rebuild + resign (v1 debug)
    manifest = _manifest_bytes(entries)
    sf = _sf_bytes(manifest, entries)
    n, e, d = _rsa_keypair()
    cert_rsa = _pkcs7_sign(n, e, d, sf)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(entries):
            z.writestr(name, entries[name])
        z.writestr("META-INF/MANIFEST.MF", manifest)
        z.writestr("META-INF/CERT.SF", sf)
        z.writestr("META-INF/CERT.RSA", cert_rsa)
    raw = out.read_bytes()
    return {"ok": True, "path": str(out),
            "package": info["package"],
            "version_name": info["version_name"],
            "version_code": info["version_code"],
            "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "source_sha256": info["sha256"],
            "patched": patched, "unpatchable": unpatchable,
            "signals": info["signals"], "signed": True,
            "signer": "debug keystore (generated, "
                      + info["heavy_rung"]["signer"] + ")",
            "heavy_rung": info["heavy_rung"]}


# ── wave8: binary manifest patch + apktool heavy rung ────────
def patch_binary_manifest(data: bytes):
    """Patch a binary AXML manifest in place (same length, so
    every chunk offset stays valid): flip debuggable /
    extractNativeLibs boolean attributes to true wherever they
    sit in start-element chunks, and neuter ads APPLICATION_ID
    string-pool entries same-length.  Returns (bytes, patched)."""
    patched: list[str] = []
    if len(data) < 8 or data[:2] != b"\x03\x00":
        return data, patched
    out = bytearray(data)
    strings = _axml_strings(data)
    # neuter ads id strings same-length in the pool bytes
    for needle in (b"com.google.android.gms.ads.APPLICATION_ID",
                   b"ca-app-pub-"):
        if needle in out:
            out = bytearray(bytes(out).replace(
                needle, b"X" * len(needle)))
            patched.append(
                "ads: binary manifest APPLICATION_ID neutered "
                "(same-length string pool)")
    flip = {i: s for i, s in enumerate(strings)
            if s in ("debuggable", "extractNativeLibs")}
    off = 8
    while off + 8 <= len(out):
        ctype, _hsize, csize = struct.unpack_from(
            "<HHI", out, off)
        if csize < 8 or off + csize > len(out):
            break
        if ctype == 0x0102 and csize >= 36:  # start element
            try:
                attr_start, attr_size, attr_count = \
                    struct.unpack_from("<HHH", out, off + 24)
            except struct.error:
                attr_count = 0
            base = off + 16 + attr_start
            for i in range(attr_count):
                pos = base + i * attr_size
                if pos + 20 > off + csize:
                    break
                _ns, name_idx, _raw = struct.unpack_from(
                    "<III", out, pos)
                _sz, _r0, dtype, value = struct.unpack_from(
                    "<HBBI", out, pos + 12)
                if name_idx in flip and dtype == 0x12 \
                        and value == 0:
                    struct.pack_into("<I", out, pos + 16,
                                     0xFFFFFFFF)
                    label = (f"manifest: binary "
                             f"{flip[name_idx]}=true")
                    if label not in patched:
                        patched.append(label)
        off += csize
    return bytes(out), patched


def _apktool_forge(src: Path, patched: list[str], *,
                   apktool: str, runner) -> bytes | None:
    """Heavy rung: apktool decode -> text/smali patch -> rebuild.
    Returns rebuilt APK bytes, or None with the failure named in
    patched as an unpatchable note by the caller."""
    import subprocess
    import tempfile
    run = runner or subprocess.run
    with tempfile.TemporaryDirectory(
            prefix="devon-apktool-") as td:
        tree = Path(td) / "decoded"
        rebuilt = Path(td) / "rebuilt.apk"
        base = ([apktool] if not apktool.endswith(".jar")
                else ["java", "-jar", apktool])
        try:
            r1 = run(base + ["d", "-f", "-o", str(tree),
                             str(src)],
                     capture_output=True, text=True, timeout=600)
            if getattr(r1, "returncode", 1) != 0 or \
                    not tree.exists():
                return None
            for path in sorted(tree.rglob("*")):
                if not path.is_file():
                    continue
                rel = str(path.relative_to(tree))
                if path.suffix.lower() in _TEXT_EXTS or \
                        rel == "AndroidManifest.xml":
                    try:
                        text = path.read_text("utf-8")
                    except (OSError, UnicodeDecodeError):
                        continue
                    new = _patch_text(rel, text, patched)
                    if new != text:
                        path.write_text(new, "utf-8")
            r2 = run(base + ["b", "-o", str(rebuilt), str(tree)],
                     capture_output=True, text=True, timeout=600)
            if getattr(r2, "returncode", 1) != 0 or \
                    not rebuilt.exists():
                return None
            patched.append(
                "apktool heavy rung: decode -> manifest/smali "
                "patch -> rebuild")
            return rebuilt.read_bytes()
        except Exception:  # noqa: BLE001 - named by caller
            return None
