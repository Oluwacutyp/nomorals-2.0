"""Encrypted credential vault for trial accounts.

When the owner tries a platform, each account's login + password are
stored encrypted under ``~/.nomorals`` (never in the repo, never in
chat logs) so they can be re-delivered on request. Multiple completed
accounts per platform accumulate side by side (wave 59): storing a
second login never overwrites the first, re-storing the same login is
an exactly-once update of that account, and the only count limit is
the owner's own cap (``NM_TRIAL_VAULT_MAX_PER_PLATFORM``, unlimited by
default; the trial flow's ``max_accounts_per_service`` owner option
governs signup assists across both vaults).

Crypto (stdlib only, no new dependency):
* a 32-byte random master key lives in ``trial.key`` (mode 0600, next to
  the data — it protects against casual eyeballs, not a stolen device);
* each entry is sealed independently: ``scrypt`` KDF (per-entry salt) +
  HMAC-SHA256 counter keystream (AES-free CTR) + encrypt-then-MAC.
Tampering with the file fails the MAC and the entry is reported unreadable.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any
from .failures import record_failure

__all__ = ["TrialVault", "TrialVaultCapError"]

_SALT_LEN = 16
_NONCE_LEN = 16
_TAG_LEN = 32
_MAGIC = b"NMTRIAL1"

#: a stored credential older than this is flagged ``stale`` so the owner
#: gets a rotation nudge instead of silently trusting an ancient password.
_STALE_AFTER_SECONDS = 90 * 24 * 3600

#: secret-free access audit log, next to the data file.  Every store/get/
#: delete/list appends one JSON line: timestamp, action, platform — never
#: the secret itself.  Best practice: a credential nobody audits is a
#: credential nobody can investigate.
_AUDIT_LOG_NAME = "trial_access.jsonl"


def _derive(master: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(master, salt=salt, n=1 << 14, r=8, p=1, dklen=32)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(out[:length])


def _seal(master: bytes, plaintext: bytes) -> bytes:
    salt = secrets.token_bytes(_SALT_LEN)
    nonce = secrets.token_bytes(_NONCE_LEN)
    key = _derive(master, salt)
    ct = bytes(p ^ k for p, k in zip(plaintext, _keystream(key, nonce, len(plaintext))))
    tag = hmac.new(key, nonce + ct, hashlib.sha256).digest()[:_TAG_LEN]
    return _MAGIC + salt + nonce + tag + ct


def _open(master: bytes, blob: bytes) -> bytes:
    if not blob.startswith(_MAGIC) or len(blob) < len(_MAGIC) + _SALT_LEN + _NONCE_LEN + _TAG_LEN:
        raise ValueError("not a sealed trial credential")
    off = len(_MAGIC)
    salt = blob[off:off + _SALT_LEN]
    nonce = blob[off + _SALT_LEN:off + _SALT_LEN + _NONCE_LEN]
    tag = blob[off + _SALT_LEN + _NONCE_LEN:off + _SALT_LEN + _NONCE_LEN + _TAG_LEN]
    ct = blob[off + _SALT_LEN + _NONCE_LEN + _TAG_LEN:]
    off = off + _SALT_LEN + _NONCE_LEN + _TAG_LEN
    key = _derive(master, salt)
    expect = hmac.new(key, nonce + ct, hashlib.sha256).digest()[:_TAG_LEN]
    if not hmac.compare_digest(tag, expect):
        raise ValueError("credential tampered with or wrong key (MAC mismatch)")
    return bytes(c ^ k for c, k in zip(ct, _keystream(key, nonce, len(ct))))


class TrialVaultCapError(ValueError):
    """The owner's own per-platform trial-account cap is reached.

    Labelled owner-configured; carries ``platform`` / ``cap`` /
    ``existing`` (logins, never secrets). Unlimited by default."""

    def __init__(self, platform: str, cap: int, existing: list[str]):
        self.platform = platform
        self.cap = cap
        self.existing = list(existing)
        super().__init__(
            f"owner-configured cap reached for {platform}: "
            f"{len(existing)} stored account(s) at "
            f"NM_TRIAL_VAULT_MAX_PER_PLATFORM={cap} — delete an "
            "account or raise/clear the cap to store another")


def _env_cap() -> int | None:
    raw = os.environ.get("NM_TRIAL_VAULT_MAX_PER_PLATFORM", "").strip()
    if raw.lower() in ("", "0", "none", "unlimited"):
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


class TrialVault:
    """Store / fetch / list trial credentials, many per platform.

    On-disk shape: ``{platform: [entry, ...]}`` (oldest first); the
    legacy ``{platform: entry}`` single-row shape is read transparently
    and migrated on the next write to that platform. ``get`` returns
    the most recently stored account (or a named ``login=``);
    ``get_all`` returns every account for the platform."""

    def __init__(self, home: str | Path, *,
                 max_per_platform: int | None = None) -> None:
        self.home = Path(os.path.expanduser(str(home)))
        self.key_path = self.home / "trial.key"
        self.data_path = self.home / "trial_accounts.json"
        #: Explicit owner cap; None = resolve from env at store time
        #: (unlimited when unset). 0 also means unlimited.
        self.max_per_platform = (
            max_per_platform if (max_per_platform or 0) > 0 else None)

    # ── key material ─────────────────────────────────────────────────────────
    def _master(self) -> bytes:
        if self.key_path.exists():
            data = self.key_path.read_bytes()
            if len(data) == 32:
                return data
            # A malformed key file is NOT silently replaced: overwriting it
            # would destroy the key material for every stored credential
            # while new stores kept working under the new key — a silent,
            # total loss.  Fail loud and leave the file untouched so the
            # original key can be restored and the credentials recovered.
            raise ValueError(
                f"trial vault key file is corrupt (expected 32 bytes, "
                f"found {len(data)}) — refusing to overwrite it. Restore "
                "the original trial.key to recover stored credentials.")
        self.home.mkdir(parents=True, exist_ok=True)
        master = secrets.token_bytes(32)
        fd = os.open(str(self.key_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(master)
        return master

    # ── persistence ──────────────────────────────────────────────────────────
    def _read_all(self) -> dict[str, Any]:
        if not self.data_path.exists():
            return {}
        try:
            raw = json.loads(self.data_path.read_text("utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception as exc:  # noqa: BLE001 - corrupt file → start fresh, keep old
            record_failure("vault._read_all", exc)
            self.data_path.rename(self.data_path.with_suffix(".corrupt"))
            return {}

    def _write_all(self, all: dict[str, Any]) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.data_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(all, indent=2), "utf-8")
        os.replace(tmp, self.data_path)

    # ── secret-free access audit ───────────────────────────────────────────
    def _audit(self, action: str, platform: str, *, ok: bool = True) -> None:
        """Append one audit row. Never carries secrets — platform only."""
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            row = {
                "ts": time.time(),
                "action": action,
                "platform": platform,
                "ok": ok,
            }
            with open(self.home / _AUDIT_LOG_NAME, "a",
                       encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
        except Exception as exc:  # noqa: BLE001 - audit never breaks the action
            record_failure("vault._audit", exc)

    def audit_trail(self, platform: str = "",
                    limit: int = 50) -> list[dict]:
        """Recent secret-free access rows, newest first (for review)."""
        path = self.home / _AUDIT_LOG_NAME
        if not path.exists():
            return []
        rows: list[dict] = []
        try:
            for line in path.read_text("utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception as exc:  # noqa: BLE001 - skip corrupt lines
                    record_failure("vault.audit_trail.line", exc)
                    continue
                if isinstance(row, dict) and (
                        not platform or row.get("platform") == platform):
                    rows.append(row)
        except Exception as exc:  # noqa: BLE001 - best-effort read
            record_failure("vault.audit_trail.read", exc)
            return []
        rows.sort(key=lambda r: r.get("ts", 0), reverse=True)
        return rows[:limit]

    @staticmethod
    def _age_fields(entry: dict) -> dict:
        """Rotation signal: how old is this credential?"""
        saved = float(entry.get("saved_at") or 0)
        age = max(0.0, time.time() - saved) if saved else 0.0
        return {
            "age_days": round(age / 86400, 1),
            "stale": bool(saved) and age > _STALE_AFTER_SECONDS,
        }

    # ── row shape ────────────────────────────────────────────────────────────
    @staticmethod
    def _rows(all: dict[str, Any], platform: str) -> list[dict]:
        """Entries for one platform, oldest first (legacy dict = 1 row)."""
        raw = all.get(platform)
        if isinstance(raw, list):
            return [e for e in raw if isinstance(e, dict)]
        if isinstance(raw, dict):
            return [raw]
        return []

    def _cap(self) -> int | None:
        return self.max_per_platform if self.max_per_platform else _env_cap()

    def _unseal(self, platform: str, entry: dict) -> dict:
        try:
            secret = _open(self._master(),
                           bytes.fromhex(entry["secret"])).decode("utf-8")
        except Exception as exc:  # noqa: BLE001 - report, don't crash
            record_failure("vault.get", exc)
            self._audit("get", platform, ok=False)
            return {**entry, "secret": None, "unreadable": True,
                    **self._age_fields(entry)}
        self._audit("get", platform)
        return {**entry, "secret": secret, **self._age_fields(entry)}

    # ── API ──────────────────────────────────────────────────────────────────
    def store(self, platform: str, login: str, secret: str,
              note: str = "", *, replace: bool = False) -> dict:
        """Store one account; additional logins accumulate.

        Same login (case-insensitive) updates that account in place —
        exactly-once for retries/rotation — and moves it to most
        recent. A new login appends; it never overwrites another
        account. ``replace=True`` keeps the legacy single-row
        semantics for internal wrapper records (the identity binder's
        ``<service>#identities`` entry, whose sealed payload already
        holds every identity). Creating a new row under the owner's
        cap raises :class:`TrialVaultCapError`; updates never do."""
        platform = platform.strip().lower()
        if not platform or not login or not secret:
            raise ValueError("platform, login and secret are all required")
        all = self._read_all()
        rows = self._rows(all, platform)
        entry = {
            "platform": platform,
            "login": login,
            "secret": _seal(self._master(), secret.encode("utf-8")).hex(),
            "note": note,
            "saved_at": time.time(),
        }
        if replace:
            overwrote = bool(rows)
            all[platform] = [entry]
            self._write_all(all)
            self._audit("store", platform)
            return {"platform": platform, "login": login,
                    "overwrote": overwrote, "count": 1,
                    "logins": [login]}
        key = login.strip().lower()
        existing = next(
            (r for r in rows
             if str(r.get("login") or "").strip().lower() == key), None)
        overwrote = existing is not None
        if not overwrote:
            cap = self._cap()
            if cap is not None and len(rows) >= cap:
                raise TrialVaultCapError(
                    platform, cap,
                    [str(r.get("login") or "?") for r in rows])
            rows = rows + [entry]
        else:
            rows = [r for r in rows if r is not existing] + [entry]
        all[platform] = rows
        self._write_all(all)
        self._audit("store", platform)
        return {"platform": platform, "login": login,
                "overwrote": overwrote, "count": len(rows),
                "logins": [str(r.get("login") or "?") for r in rows]}

    def get(self, platform: str, login: str = "") -> dict | None:
        """One account: ``login=`` names it, else most recently stored."""
        platform = platform.strip().lower()
        rows = self._rows(self._read_all(), platform)
        if login:
            key = login.strip().lower()
            rows = [r for r in rows
                    if str(r.get("login") or "").strip().lower() == key]
        if not rows:
            self._audit("get", platform, ok=False)
            return None
        return self._unseal(platform, rows[-1])

    def get_all(self, platform: str) -> list[dict]:
        """Every stored account for ``platform``, oldest first."""
        platform = platform.strip().lower()
        rows = self._rows(self._read_all(), platform)
        if not rows:
            self._audit("get", platform, ok=False)
            return []
        return [self._unseal(platform, r) for r in rows]

    def list(self) -> list[dict]:
        """Secret-free rows, one per stored account."""
        self._audit("list", "")
        out = []
        all = self._read_all()
        for platform in sorted(all):
            for entry in self._rows(all, platform):
                out.append({
                    "platform": platform,
                    "login": entry.get("login", "?"),
                    "note": entry.get("note", ""),
                    "saved_at": entry.get("saved_at", 0.0),
                    **self._age_fields(entry),
                })
        return out

    def delete(self, platform: str, login: str = "") -> bool:
        """Delete one account (``login=``) or every account for the
        platform (omitted). True when anything was removed."""
        platform = platform.strip().lower()
        all = self._read_all()
        rows = self._rows(all, platform)
        if not rows:
            self._audit("delete", platform, ok=False)
            return False
        if login:
            key = login.strip().lower()
            kept = [r for r in rows
                    if str(r.get("login") or "").strip().lower() != key]
            if len(kept) == len(rows):
                self._audit("delete", platform, ok=False)
                return False
            if kept:
                all[platform] = kept
            else:
                del all[platform]
        else:
            del all[platform]
        self._write_all(all)
        self._audit("delete", platform)
        return True

    @staticmethod
    def mask(secret: str) -> str:
        """Display form for chat: first/last char only (or dots when short)."""
        if len(secret) <= 4:
            return "••••"
        return f"{secret[0]}…{secret[-1]} ({len(secret)} chars)"
