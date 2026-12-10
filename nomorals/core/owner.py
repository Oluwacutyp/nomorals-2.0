"""Owner identity seal — who the owner is, proved in code, not env.

Two-part unlock, both checked here:

  1. **identity claim** — one of :data:`OWNER_IDENTITIES`, ingrained in this
     file.  The names are public handles, so a claim alone proves nothing.
  2. **passphrase proof** — verified against :data:`PASSPHRASE_SEAL`, a
     salted SHA-256 hash baked into this file by ``nm owner seal``.
     The passphrase itself never appears in code, logs, or audit records.

Why in code and not env: the owner asked for the unlock to live with the
program, not beside it.  A salted hash in a (public) repo reveals nothing —
an attacker learns the salt and the digest, which buys them nothing without
the passphrase.  The names stay as the identity half on purpose: unlocking
requires *being* the owner *and* proving it.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

__all__ = [
    "OWNER_IDENTITIES",
    "PASSPHRASE_SEAL",
    "MIN_PASSPHRASE_LEN",
    "V2_ITERATIONS",
    "is_owner_identity",
    "seal_configured",
    "seal_version",
    "verify_passphrase",
    "verify_and_migrate_passphrase",
    "verify_owner",
    "make_seal",
    "make_seal_v1",
    "bake_seal",
]

#: The owner's ingrained identities.  Public handles — the *claim* half of
#: the unlock, never the proof half.
OWNER_IDENTITIES: tuple[str, ...] = ("oluwacutyp", "peace", "peacethefirt1")

#: Salted passphrase seal, format ``v1$<salt_hex>$<hash_hex>``.
#: Written by ``nm owner seal`` — never hand-edit, never commit a plaintext
#: passphrase here.
PASSPHRASE_SEAL = ""

#: Minimum passphrase length enforced at seal time.
MIN_PASSPHRASE_LEN = 20


def is_owner_identity(name: str) -> bool:
    """True when ``name`` claims one of the ingrained owner identities."""
    claimed = (name or "").strip().lower()
    return bool(claimed) and claimed in OWNER_IDENTITIES


def seal_configured() -> bool:
    """True when a passphrase seal has been baked into this file."""
    return bool(PASSPHRASE_SEAL) and (
        PASSPHRASE_SEAL.startswith("v1$") or PASSPHRASE_SEAL.startswith("v2$"))


def seal_version(seal: str | None = None) -> str:
    """``"v1"`` / ``"v2"`` / ``""`` for the baked (or given) seal."""
    candidate = PASSPHRASE_SEAL if seal is None else (seal or "")
    if candidate.startswith("v2$"):
        return "v2"
    if candidate.startswith("v1$"):
        return "v1"
    return ""


def _check_format(seal: str) -> tuple[str, str] | None:
    try:
        version, salt_hex, hash_hex = (seal or "").split("$")
    except ValueError:
        return None
    if version != "v1" or not salt_hex or not hash_hex:
        return None
    return salt_hex, hash_hex


def _check_format_v2(seal: str) -> tuple[str, int, str] | None:
    try:
        version, salt_hex, iters, hash_hex = (seal or "").split("$")
    except ValueError:
        return None
    if version != "v2" or not salt_hex or not hash_hex:
        return None
    try:
        iterations = int(iters)
    except ValueError:
        return None
    if iterations < 100_000:
        return None  # absurdly cheap — treat as malformed, not weak
    return salt_hex, iterations, hash_hex


#: PBKDF2 work factor for new seals (OWASP 2023 guidance: 600k for SHA-256).
V2_ITERATIONS = 600_000


def verify_passphrase(secret: str, *, migrate: bool = False) -> bool:
    """True when ``secret`` matches the baked seal.  Constant-time.

    Verifies both ``v1$`` (legacy single-round SHA-256) and ``v2$``
    (PBKDF2-HMAC-SHA256) seals. ``v1`` verification still works so a
    legacy seal can be used — but it is a migration path, not a
    destination: with ``migrate=True`` a successful ``v1`` verify
    replaces the baked seal with a fresh ``v2`` seal (see
    :func:`verify_and_migrate_passphrase`, which reports the new seal
    instead of baking it silently). New seals are never ``v1``
    (:func:`make_seal_v1` refuses by default).
    """
    if not secret or not PASSPHRASE_SEAL:
        return False
    if PASSPHRASE_SEAL.startswith("v2$"):
        parsed = _check_format_v2(PASSPHRASE_SEAL)
        if not parsed:
            return False
        salt_hex, iterations, hash_hex = parsed
        try:
            salt = bytes.fromhex(salt_hex)
        except ValueError:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", secret.encode("utf-8"), salt, iterations).hex()
        return hmac.compare_digest(digest, hash_hex)
    parsed = _check_format(PASSPHRASE_SEAL)
    if not parsed:
        return False
    salt_hex, hash_hex = parsed
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    digest = hashlib.sha256(salt + secret.encode("utf-8")).hexdigest()
    ok = hmac.compare_digest(digest, hash_hex)
    if ok and migrate:
        # M-12: migrate on next successful verify — replace the baked
        # v1 seal with a fresh v2 seal. A bake failure must not turn a
        # successful verify into a denial.
        try:
            bake_seal(make_seal(secret))
        except Exception:  # noqa: BLE001 - verify stays True; migration retries
            pass
    return ok


def verify_and_migrate_passphrase(
    secret: str, *, bake: bool = False, path: str | None = None,
) -> tuple[bool, str | None]:
    """Verify ``secret``; on a successful ``v1`` verify, migrate to v2.

    Returns ``(ok, new_v2_seal_or_None)``. When the baked seal is
    already ``v2`` (or verification fails), the second element is
    ``None`` — nothing to migrate. When the baked seal is ``v1`` and
    the secret verifies, a fresh ``v2`` seal is minted and returned;
    with ``bake=True`` it is also written into this module (or ``path``)
    via :func:`bake_seal`, so the next verify is ``v2``-only. The
    secret itself is never returned or stored. (M-12: migrate on next
    successful verify.)
    """
    if not secret or not PASSPHRASE_SEAL:
        return False, None
    if PASSPHRASE_SEAL.startswith("v2$"):
        return verify_passphrase(secret), None
    if not verify_passphrase(secret):
        return False, None
    new_seal = make_seal(secret)
    if bake:
        bake_seal(new_seal, path)
    return True, new_seal


def verify_owner(identity: str, secret: str) -> bool:
    """Full unlock check: known identity claim AND valid passphrase proof."""
    return is_owner_identity(identity) and verify_passphrase(secret)


def make_seal(secret: str) -> str:
    """Build a ``v2$`` seal string from a passphrase.

    PBKDF2-HMAC-SHA256 with 600k iterations (OWASP guidance) — a stolen
    seal file no longer falls to a fast GPU hash. Raises
    :class:`ValueError` when the passphrase is too weak to serve as
    the proof half.  The secret itself is never returned or stored.
    """
    if not secret or len(secret) < MIN_PASSPHRASE_LEN:
        raise ValueError(
            f"passphrase must be at least {MIN_PASSPHRASE_LEN} characters"
        )
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", secret.encode("utf-8"), salt, V2_ITERATIONS).hex()
    return f"v2${salt.hex()}${V2_ITERATIONS}${digest}"


def make_seal_v1(secret: str, *, allow_legacy: bool = False) -> str:
    """Legacy ``v1$`` seal (single-round SHA-256). REFUSED by default
    (M-12): a single-round SHA-256 seal falls to a fast GPU hash, so
    new ``v1`` seals are not created. Pass ``allow_legacy=True`` only
    for legacy migration tooling that must reproduce a ``v1`` seal
    transiently (e.g. to test a ``v1`` → ``v2`` migration); new seals
    should use :func:`make_seal` (v2)."""
    if not allow_legacy:
        raise ValueError(
            "refusing to create a v1 passphrase seal (single-round "
            "SHA-256); use make_seal() for a v2 seal, or pass "
            "allow_legacy=True only for legacy migration tooling")
    if not secret or len(secret) < MIN_PASSPHRASE_LEN:
        raise ValueError(
            f"passphrase must be at least {MIN_PASSPHRASE_LEN} characters"
        )
    salt = secrets.token_bytes(16)
    digest = hashlib.sha256(salt + secret.encode("utf-8")).hexdigest()
    return f"v1${salt.hex()}${digest}"


_SEAL_RE = re.compile(r'^PASSPHRASE_SEAL = ""$', re.MULTILINE)
_SEAL_SET_RE = re.compile(r'^PASSPHRASE_SEAL = ".*"$', re.MULTILINE)


def bake_seal(seal: str, path: str | None = None, *,
              allow_v1: bool = False) -> str:
    """Write ``seal`` into this module's ``PASSPHRASE_SEAL`` constant.

    Returns the file path written.  Used by ``nm owner seal``; not called
    at runtime. Only ``v2`` seals are baked by default (M-12: refuse to
    create ``v1`` seals); pass ``allow_v1=True`` only for legacy
    migration tooling that must temporarily restore a ``v1`` seal.
    """
    import pathlib

    if seal.startswith("v1$") and not allow_v1:
        raise ValueError(
            "refusing to bake a v1 passphrase seal; use a v2 seal "
            "(make_seal), or pass allow_v1=True for legacy migration only")
    if not _check_format(seal) and not _check_format_v2(seal):
        raise ValueError("not a valid v1/v2 seal string")
    target = pathlib.Path(path) if path else pathlib.Path(__file__)
    src = target.read_text(encoding="utf-8")
    replacement = f'PASSPHRASE_SEAL = "{seal}"'
    if _SEAL_RE.search(src):
        src = _SEAL_RE.sub(replacement, src, count=1)
    elif _SEAL_SET_RE.search(src):
        src = _SEAL_SET_RE.sub(replacement, src, count=1)
    else:
        raise ValueError("PASSPHRASE_SEAL constant not found — file changed?")
    target.write_text(src, encoding="utf-8")
    return str(target)
