"""Cipher tool for encryption/decryption operations."""

from __future__ import annotations

import base64
import hashlib
import hmac as hmac_module
from typing import Any


def cipher_tool(action: str = "", data: str = "", algorithm: str = "",
                shift: int = 0, keyword: str = "", decrypt: bool = False,
                key: str = "", passphrase: str = "", blob: str = "",
                mode: str = "", iterations: int = 0,
                **kwargs) -> dict[str, Any]:
    """Cipher tool supporting classic ciphers, modern encryption, and HMAC."""
    
    if action == "classic":
        return _handle_classic(data, algorithm, shift, keyword, decrypt)
    elif action == "hmac":
        return _handle_hmac(key, data)
    elif action == "formats":
        # Honest list: only what the audited core cipher actually supports.
        # (Earlier text advertised aes-gcm/chacha20 — the core has no such
        # modes; encrypt with mode=gcm raised CipherError.)
        return {"algorithms": ["aes-ctr", "aes-cbc", "caesar", "vigenere",
                               "atbash", "b64"],
                "note": "encrypt/decrypt use passphrase KDF (PBKDF2) + "
                        "encrypt-then-HMAC; mode ctr (default) or cbc"}
    elif action == "encrypt":
        return _handle_encrypt(data, key, algorithm, passphrase=passphrase,
                               mode=mode, iterations=iterations)
    elif action == "decrypt":
        return _handle_decrypt(blob or data, key, algorithm,
                               passphrase=passphrase)
    
    return {"error": f"Unknown action: {action}"}


def _handle_classic(data: str, algorithm: str, shift: int, keyword: str, decrypt: bool) -> dict[str, Any]:
    """Handle classic cipher operations."""
    result = data
    if algorithm not in ("caesar", "vigenere", "atbash", "b64"):
        # Never dress plaintext up as ciphertext: an unknown
        # classic algorithm is an error, not a pass-through.
        return {"error": f"Unknown classic algorithm: {algorithm}"}
    if algorithm == "vigenere" and not any(c.isalpha() for c in keyword):
        return {"error": "vigenere needs an alphabetic keyword"}
    if algorithm == "caesar":
        s = -shift if decrypt else shift
        result = _caesar_cipher(data, s)
    elif algorithm == "vigenere":
        result = _vigenere_cipher(data, keyword, decrypt)
    elif algorithm == "atbash":
        result = _atbash_cipher(data)
    elif algorithm == "b64":
        if decrypt:
            try:
                result = base64.b64decode(
                    data.encode(), validate=True).decode()
            except Exception:
                return {"error": "invalid base64 input"}
        else:
            result = base64.b64encode(data.encode()).decode()
    
    return {"data": result}


def _caesar_cipher(text: str, shift: int) -> str:
    """Apply Caesar cipher."""
    result = []
    for char in text:
        if char.isalpha():
            base = ord('A') if char.isupper() else ord('a')
            result.append(chr((ord(char) - base + shift) % 26 + base))
        else:
            result.append(char)
    return ''.join(result)


def _vigenere_cipher(text: str, keyword: str, decrypt: bool) -> str:
    """Apply Vigenère cipher."""
    if not keyword:
        return text
    
    result = []
    keyword = keyword.lower()
    key_len = len(keyword)
    key_index = 0
    
    for char in text:
        if char.isalpha():
            base = ord('A') if char.isupper() else ord('a')
            key_char = keyword[key_index % key_len]
            key_shift = ord(key_char) - ord('a')
            if decrypt:
                key_shift = -key_shift
            result.append(chr((ord(char) - base + key_shift) % 26 + base))
            key_index += 1
        else:
            result.append(char)
    
    return ''.join(result)


def _atbash_cipher(text: str) -> str:
    """Apply Atbash cipher."""
    result = []
    for char in text:
        if char.isalpha():
            if char.isupper():
                result.append(chr(ord('Z') - (ord(char) - ord('A'))))
            else:
                result.append(chr(ord('z') - (ord(char) - ord('a'))))
        else:
            result.append(char)
    return ''.join(result)


def _handle_hmac(key: str, data: str) -> dict[str, Any]:
    """Generate HMAC."""
    digest = hmac_module.new(key.encode(), data.encode(), hashlib.sha256).hexdigest()
    return {"digest": digest}


def _key_bytes(key: str) -> bytes:
    """A raw AES key: hex when it looks like one, UTF-8 bytes otherwise.

    Length legality (16/24/32) is the core's job — it raises CipherError.
    """
    if not key:
        return b""
    probe = key.strip()
    if len(probe) in (32, 48, 64):
        try:
            return bytes.fromhex(probe)
        except ValueError:  # noqa: E103 - not hex; falls through to UTF-8 bytes
            pass
    return probe.encode("utf-8")


def _handle_encrypt(data: str, key: str, algorithm: str, *, passphrase: str = "",
                    mode: str = "", iterations: int = 0) -> dict[str, Any]:
    """Encrypt to an authenticated ``nmc1`` blob via the core cipher.

    The core is the audited implementation (FIPS-197 AES, PBKDF2,
    encrypt-then-HMAC): this tool must stay a thin bridge, never a second
    crypto stack.
    """
    from ..core import cipher as core

    if not data:
        raise core.CipherError("encrypt needs 'data'")
    if not passphrase and not key:
        raise core.CipherError("encrypt needs a passphrase or a key")
    raw_mode = (mode or algorithm or "ctr").strip().lower()
    # Accept "aes-ctr"/"aes-cbc" spellings; anything else fails honestly
    # in the core ("mode must be 'ctr' or 'cbc'") instead of silently
    # encrypting under the default.
    norm = {"ctr": "ctr", "aes-ctr": "ctr",
            "cbc": "cbc", "aes-cbc": "cbc"}.get(raw_mode)
    if norm is None:
        raise core.CipherError(
            f"unsupported aes mode {raw_mode!r}: want ctr or cbc "
            "(the core has no gcm/chacha20 modes)")
    kwargs: dict = {"passphrase": passphrase or "", "key": _key_bytes(key),
                    "mode": norm}
    if iterations:
        kwargs["iterations"] = int(iterations)
    return {"blob": core.aes_encrypt(data, **kwargs), "format": "nmc1:v1"}


def _handle_decrypt(blob_text: str, key: str, algorithm: str, *,
                    passphrase: str = "") -> dict[str, Any]:
    """Decrypt an ``nmc1`` blob; integrity failure is an error, never garbage."""
    from ..core import cipher as core

    if not blob_text:
        raise core.CipherError("decrypt needs 'blob'")
    plain = core.aes_decrypt(blob_text, passphrase=passphrase or "",
                             key=_key_bytes(key))
    try:
        return {"data": plain.decode("utf-8")}
    except UnicodeDecodeError:
        return {"data": "", "data_b64": base64.b64encode(plain).decode()}


def register(registry: Any) -> None:
    """Register cipher tool — unless the richer agents.cipher tool
    (vault + derive on top of the same crypto) already claimed the
    name. Both used to register "cipher"; this subset registered first
    and shadowed the superset. Not in the builtin list anymore;
    standalone registration still works."""
    if registry.get("cipher") is not None:
        return
    registry.register(
        "cipher",
        cipher_tool,
        description="Encrypt, decrypt, and hash data using various cipher methods",
        capability="cipher",
        parameters={
            "action": {"type": "string", "description": "Action: classic, hmac, formats, encrypt, decrypt"},
            "data": {"type": "string", "description": "Data to process"},
            "algorithm": {"type": "string", "description": "Cipher algorithm"},
            "shift": {"type": "integer", "description": "Shift for Caesar cipher"},
            "keyword": {"type": "string", "description": "Keyword for Vigenère cipher"},
            "decrypt": {"type": "boolean", "description": "Whether to decrypt"},
            "key": {"type": "string", "description": "Encryption key"},
            "passphrase": {"type": "string", "description": "KDF passphrase (encrypt/decrypt)"},
            "blob": {"type": "string", "description": "nmc1:v1 blob (decrypt)"},
            "mode": {"type": "string", "description": "aes mode: ctr (default) | cbc"}
        }
    )


# --- Wave 122: cipher parity composition ---------------------------
# cipher_query composes this organ (classic ciphers + HMAC + the
# audited core AES nmc1 blob) into one validated query surface for
# endpoint / brain / plain-words parity. Secrets (key, passphrase,
# keyword) are inputs only: never echoed in any result or rendering.

CIPHER_QUERY_ACTIONS = ("status", "home", "algorithms", "classic",
                        "hash", "hmac", "encrypt", "decrypt")
_CIPHER_SOURCE = ("computed locally (core cipher, nmc1:v1 "
                  "encrypt-then-HMAC; no network)")
_CIPHER_CLASSIC = ("caesar", "vigenere", "atbash", "b64", "xor")
_CIPHER_HASHES = ("sha256", "sha512", "sha3-256", "blake2b",
                  "sha1", "md5")
_CIPHER_MODES = ("ctr", "cbc")


def _cq_err(message: str, kind: str = "bad_input") -> dict[str, Any]:
    return {"ok": False, "error": message, "error_kind": kind,
            "source": _CIPHER_SOURCE}


def _cq_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def _cq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _cq_algorithms() -> list[dict[str, Any]]:
    rows = [{"algorithm": "aes-ctr", "kind": "modern",
             "needs": "passphrase or key",
             "note": "default mode, authenticated nmc1:v1 blob"},
            {"algorithm": "aes-cbc", "kind": "modern",
             "needs": "passphrase or key",
             "note": "authenticated nmc1:v1 blob"}]
    rows += [{"algorithm": a, "kind": "classic",
              "needs": {"caesar": "shift", "vigenere": "keyword",
                        "xor": "key"}.get(a, "nothing"),
              "note": "obfuscation, not security"}
             for a in _CIPHER_CLASSIC]
    rows += [{"algorithm": h, "kind": "hash", "needs": "nothing",
              "note": "one-way digest"} for h in _CIPHER_HASHES]
    rows.append({"algorithm": "hmac-sha256", "kind": "mac",
                 "needs": "key", "note": "keyed digest"})
    return rows


def cipher_query(action: str = "status", *, data: str = "",
                 algorithm: str = "", shift: Any = 0,
                 keyword: str = "", decrypt: Any = False,
                 key: str = "", passphrase: str = "",
                 blob: str = "", mode: str = "",
                 iterations: Any = 0, limit: Any = 20,
                 offset: Any = 0) -> dict[str, Any]:
    """Compose the cipher organ. Validation before any work;
    secrets never appear in results. ``decrypt``/paging bools are
    type-checked (bool is not an int here)."""
    action = str(action or "").strip().lower()
    if action not in CIPHER_QUERY_ACTIONS:
        return _cq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(CIPHER_QUERY_ACTIONS)}")
    try:
        limit = _cq_int("limit", limit)
        offset = _cq_int("offset", offset)
        shift = _cq_int("shift", shift)
        iterations = _cq_int("iterations", iterations)
    except ValueError as exc:
        return _cq_err(str(exc))
    if limit < 1 or offset < 0:
        return _cq_err("limit must be >= 1 and offset >= 0")
    if not isinstance(decrypt, bool):
        return _cq_err("decrypt must be a boolean")
    if iterations < 0:
        return _cq_err("iterations must be >= 0")
    algorithm = str(algorithm or "").strip().lower()
    mode = str(mode or "").strip().lower()

    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(CIPHER_QUERY_ACTIONS),
                "classic": list(_CIPHER_CLASSIC),
                "hashes": list(_CIPHER_HASHES),
                "modes": list(_CIPHER_MODES),
                "format": "nmc1:v1",
                "note": "encrypt/decrypt use passphrase KDF "
                        "(PBKDF2) + encrypt-then-HMAC; classic "
                        "ciphers are obfuscation, not security",
                "source": _CIPHER_SOURCE}
    if action == "algorithms":
        page, meta = _cq_page(_cq_algorithms(), limit, offset)
        return {"ok": True, "action": action, "algorithms": page,
                **meta, "source": _CIPHER_SOURCE}
    if action == "classic":
        if algorithm not in _CIPHER_CLASSIC:
            return _cq_err(f"unknown classic algorithm "
                           f"{algorithm!r} — one of "
                           f"{', '.join(_CIPHER_CLASSIC)}")
        if not data:
            return _cq_err("classic needs 'data'")
        if algorithm == "vigenere" and not any(
                c.isalpha() for c in keyword):
            return _cq_err("vigenere needs an alphabetic keyword")
        if algorithm == "xor":
            if not key:
                return _cq_err("xor needs a key")
            raw = bytes(b ^ key.encode()[i % len(key.encode())]
                        for i, b in enumerate(
                            bytes.fromhex(data) if decrypt
                            else data.encode())) \
                if _cq_xor_ok(data, decrypt) else None
            if raw is None:
                return _cq_err("xor decrypt needs hex input")
            return {"ok": True, "action": action,
                    "algorithm": algorithm, "decrypt": decrypt,
                    "data": raw.decode("utf-8", "replace")
                    if decrypt else raw.hex(),
                    "source": _CIPHER_SOURCE}
        out = _handle_classic(data, algorithm, shift, keyword,
                              decrypt)
        if "error" in out:
            return _cq_err(out["error"])
        return {"ok": True, "action": action,
                "algorithm": algorithm, "decrypt": decrypt,
                "data": out["data"], "source": _CIPHER_SOURCE}
    if action == "hash":
        algo = algorithm or "sha256"
        if algo not in _CIPHER_HASHES:
            return _cq_err(f"unknown hash {algo!r} — one of "
                           f"{', '.join(_CIPHER_HASHES)}")
        if not data:
            return _cq_err("hash needs 'data'")
        digest = hashlib.new(algo.replace("-", "_")
                             if algo == "sha3-256" else algo,
                             data.encode()).hexdigest()
        return {"ok": True, "action": action, "algorithm": algo,
                "digest": digest, "source": _CIPHER_SOURCE}
    if action == "hmac":
        if not key:
            return _cq_err("hmac needs a key")
        if not data:
            return _cq_err("hmac needs 'data'")
        return {"ok": True, "action": action,
                "algorithm": "hmac-sha256",
                "digest": _handle_hmac(key, data)["digest"],
                "source": _CIPHER_SOURCE}
    # encrypt / decrypt over the audited core
    from ..core import cipher as core
    if action == "encrypt":
        if not data:
            return _cq_err("encrypt needs 'data'")
        if not passphrase and not key:
            return _cq_err("encrypt needs a passphrase or a key")
        raw_mode = mode or algorithm or "ctr"
        if raw_mode not in ("ctr", "aes-ctr", "cbc", "aes-cbc"):
            return _cq_err(f"unsupported aes mode {raw_mode!r}: "
                           "want ctr or cbc (the core has no "
                           "gcm/chacha20 modes)")
        try:
            out = _handle_encrypt(
                data, key, algorithm, passphrase=passphrase,
                mode=mode, iterations=iterations)
        except core.CipherError as exc:
            return _cq_err(str(exc))
        return {"ok": True, "action": action, "blob": out["blob"],
                "format": out["format"],
                "mode": "cbc" if raw_mode.endswith("cbc")
                else "ctr",
                "source": _CIPHER_SOURCE}
    if not (blob or data):
        return _cq_err("decrypt needs 'blob'")
    if not passphrase and not key:
        return _cq_err("decrypt needs a passphrase or a key")
    try:
        out = _handle_decrypt(blob or data, key, algorithm,
                              passphrase=passphrase)
    except core.CipherError as exc:
        msg = str(exc)
        # Integrity failure = wrong secret / tampered blob: a
        # refusal with no plaintext, never garbage output.
        kind = "refused" if ("integrity" in msg
                             or "padding" in msg) else "bad_input"
        return _cq_err(msg, kind)
    result = {"ok": True, "action": action, "data": out["data"],
              "format": "nmc1:v1", "source": _CIPHER_SOURCE}
    if "data_b64" in out:
        result["data_b64"] = out["data_b64"]
    return result


def _cq_xor_ok(data: str, decrypt: bool) -> bool:
    if not decrypt:
        return True
    try:
        bytes.fromhex(data)
        return True
    except ValueError:
        return False


def format_cipher_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity. Secrets are never
    in ``out``, so they can never render here."""
    if not out.get("ok"):
        return f"Cipher: {out.get('error', 'failed')}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("Cipher ready — encrypt/decrypt (aes ctr/cbc, "
                "nmc1:v1), classic "
                f"{', '.join(out['classic'])}, hashes "
                f"{', '.join(out['hashes'])}. "
                f"Source: {out['source']}.")
    if action == "algorithms":
        lines = [f"{r['algorithm']} ({r['kind']}, needs "
                 f"{r['needs']})" for r in out["algorithms"]]
        text = "Algorithms: " + "; ".join(lines)
        if out.get("has_more"):
            text += f" … more ({out['total']} total)"
        return text
    if action == "classic":
        verb = "Decoded" if out["decrypt"] else "Encoded"
        return f"{verb} ({out['algorithm']}): {out['data']}"
    if action in ("hash", "hmac"):
        return f"{out['algorithm']}: {out['digest']}"
    if action == "encrypt":
        return (f"Encrypted ({out['format']}, {out['mode']}): "
                f"{out['blob']}")
    if action == "decrypt":
        return f"Decrypted: {out['data']}"
    return "Cipher: done"
