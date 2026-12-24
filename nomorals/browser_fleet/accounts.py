"""Account registry + isolated session persistence.

Each account owns: its attestation, its stable fingerprint, its sticky
proxy binding, its credential *references* (never plaintext), and its
cookie/storage jar — isolated from every other account by construction.
Persistence writes one JSON file per account under a caller-chosen
directory; cookie values are session secrets, so files are written 0600
and reprs/logs only ever show counts.
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .fingerprint import FingerprintProfile, fingerprint_for
from .policy import AccountAttestation, PolicyError, require_secret_ref


@dataclass
class FleetAccount:
    account_id: str
    attestation: AccountAttestation
    credential_refs: dict = field(default_factory=dict)  # label -> secret://…
    region: str | None = None
    fingerprint: FingerprintProfile | None = None
    cookies: dict = field(default_factory=dict)
    storage_state: dict = field(default_factory=dict)
    enabled: bool = True

    def __post_init__(self):
        if self.attestation.account_id != self.account_id:
            raise ValueError("attestation account_id mismatch")
        for label, ref in self.credential_refs.items():
            require_secret_ref(ref, f"credential {label!r}")
        if self.fingerprint is None:
            self.fingerprint = fingerprint_for(self.account_id, region=self.region)

    def __repr__(self):
        return (f"FleetAccount({self.account_id!r}, kind={self.attestation.kind!r}, "
                f"creds={sorted(self.credential_refs)} [refs only], "
                f"cookies={len(self.cookies)} [values redacted])")

    def validate_launchable(self) -> None:
        if not self.enabled:
            raise PolicyError("account_disabled",
                              f"account {self.account_id!r} is disabled")
        self.attestation.validate()
        problems = self.fingerprint.coherence_problems()
        if problems:
            raise PolicyError("fingerprint_incoherent", "; ".join(problems))


class AccountRegistry:
    def __init__(self, state_dir: str | Path | None = None):
        self._accounts: dict = {}
        self._lock = threading.Lock()
        self.state_dir = Path(state_dir) if state_dir else None

    def register(self, account: FleetAccount) -> FleetAccount:
        with self._lock:
            if account.account_id in self._accounts:
                raise ValueError(f"duplicate account {account.account_id!r}")
            self._accounts[account.account_id] = account
        return account

    def get(self, account_id: str) -> FleetAccount:
        try:
            return self._accounts[account_id]
        except KeyError:
            raise PolicyError("unknown_account", f"no account {account_id!r}")

    def all(self) -> list:
        return list(self._accounts.values())

    def __len__(self):
        return len(self._accounts)

    # ------------------------------------------------ persistence (0600)
    def _path(self, account_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in account_id)
        return self.state_dir / f"{safe}.session.json"

    def persist(self, account_id: str) -> Path | None:
        if self.state_dir is None:
            return None
        account = self.get(account_id)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        path = self._path(account_id)
        payload = {
            "account_id": account_id,
            "fingerprint_seed": account.fingerprint.seed,
            "cookies": account.cookies,
            "storage_state": account.storage_state,
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(path)
        return path

    def restore(self, account_id: str) -> bool:
        if self.state_dir is None:
            return False
        path = self._path(account_id)
        if not path.exists():
            return False
        payload = json.loads(path.read_text(encoding="utf-8"))
        account = self.get(account_id)
        if payload.get("account_id") != account_id:
            raise PolicyError("session_account_mismatch",
                              "persisted session belongs to another account")
        account.cookies = dict(payload.get("cookies") or {})
        account.storage_state = dict(payload.get("storage_state") or {})
        return True
