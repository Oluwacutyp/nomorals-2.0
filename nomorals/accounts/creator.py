"""Account creation with human-in-the-loop checkpoints.

Account flows follow the same discipline as the connector package's
signup flows (``nomorals/connectors/checkpoints.py``) — accounts is a
lower layer and may not import connectors, so the pattern is
re-implemented here rather than imported:

* **owner-configured account cap** — by default there is NO limit on
  accounts per service (the browser fleet's disposable accounts need
  several); the owner may set ``max_accounts_per_service`` (cap=1
  restores one-per-service as the owner's own choice). A refusal under
  a cap is labelled owner-configured, never a standing policy;
* **identity of the owner's choosing** — the recorded owner identity,
  a caller-supplied identity of any name shape, or a persona from the
  identity bank. When an identity (name/email) is needed and none is
  on file or supplied, the flow pauses on a checkpoint and the owner
  supplies it (sovereignty: Devon does not guess whose name to use);
* **solver first, human fallback** — when automation hits a CAPTCHA, the
  CAPTCHA solver (``nomorals.tools.captcha``) is tried FIRST — it is ON
  by default (service backend, then owner-takeover backend as fallback).
  Only when the solver is disabled (``NM_CAPTCHA_SOLVER=0``) or the
  solve fails does the flow persist a checkpoint, ping the owner
  through the injected ``notify`` hook, and raise
  :class:`AccountCheckpointPending`. A later call to
  :meth:`AccountCreator.resume_checkpoint` continues the flow after the
  owner acts.

The solver itself lives in the higher ``tools`` layer, so it is
**injected** rather than imported here (layering: L2 may not import
L4) — see :func:`nomorals.tools.captcha.creator_solver_adapter`.

Usage:
    from nomorals.tools.captcha import creator_solver_adapter

    creator = AccountCreator(
        vault,
        notify=send_owner_ping,
        captcha_solver=creator_solver_adapter(),  # solver ON by default
    )
    creator.set_owner_identity("Death", "owner@example.com")

    try:
        creator.create_account("github", username="my-bot")
    except AccountCheckpointPending as pending:
        # solver failed or is off — owner solves the CAPTCHA, then:
        account = creator.resume_checkpoint(pending.checkpoint.id)
"""

from __future__ import annotations

import json
import os
import secrets
import string
import time
from dataclasses import dataclass, field, replace as _dc_replace
from enum import StrEnum
from typing import Any, Callable, Mapping, Optional

from ..core.checkpoints import (
    CheckpointKind,
    CheckpointState,
    DatabaseCheckpointStore,
)
from ..core.errors import NoMoralsError, NotFound
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..storage.db import Database
from ..storage.kv import KVStore
from .vault import Credential, CredentialVault

__all__ = [
    "AccountCreator",
    "AccountOwnerOptions",
    "resolve_account_owner_options",
    "PERSONA_NAME_SHAPES",
    "CreatedAccount",
    "AccountCheckpoint",
    "AccountCheckpointPending",
    "AccountExistsError",
    "MissingOwnerIdentity",
    "CheckpointKind",
    "CheckpointState",
    "CheckpointStore",
    "generate_password",
    "generate_username",
]

_log = get_logger(__name__)


class AccountExistsError(NoMoralsError):
    """Raised when a creation flow would exceed the OWNER-configured
    ``max_accounts_per_service`` cap. There is no default cap: with no
    owner cap set, a second (or Nth) account for a service is allowed.
    Carries ``service`` / ``cap`` / ``existing`` so callers can label
    the refusal as the owner's own configuration."""

    def __init__(self, message: str, *, service: str = "",
                 cap: int | None = None, existing: int = 0) -> None:
        super().__init__(message)
        self.service = service
        self.cap = cap
        self.existing = existing


#: kv_store key for the owner's standing account options.
OWNER_OPTIONS_KV_KEY = "accounts.owner_options"

#: env knobs for the same standing options (owner config, read per
#: construction). ``NM_ACCOUNTS_MAX_PER_SERVICE`` unset / ``0`` /
#: ``none`` / ``unlimited`` = no cap; a positive integer = the cap.
#: ``NM_ACCOUNTS_AUTO_CONFIRM_PERSONAS=1`` = standing authorization to
#: use drafted personas without a per-persona confirmation.
#: ``NM_ACCOUNTS_ALLOW_OWNER_CONTACTS=1`` = personas may use the
#: owner's real email/phone when the owner so chooses.
ENV_MAX_PER_SERVICE = "NM_ACCOUNTS_MAX_PER_SERVICE"
ENV_AUTO_CONFIRM_PERSONAS = "NM_ACCOUNTS_AUTO_CONFIRM_PERSONAS"
ENV_ALLOW_OWNER_CONTACTS = "NM_ACCOUNTS_ALLOW_OWNER_CONTACTS"
#: Wave 59 chat-words standing defaults: ``NM_ACCOUNTS_FORCE_NEW_ACCOUNT=1``
#: = additional-account route by default; ``NM_ACCOUNTS_PERSONA_NAME_SHAPE``
#: = ``realistic`` | ``disposable`` (unset = realistic at the use site).
ENV_FORCE_NEW_ACCOUNT = "NM_ACCOUNTS_FORCE_NEW_ACCOUNT"
ENV_PERSONA_NAME_SHAPE = "NM_ACCOUNTS_PERSONA_NAME_SHAPE"

#: Persona name shapes the owner may set as a standing default.
#: ``owner`` is deliberately not a standing shape: it means a
#: verbatim supplied name, chosen per signup (``name=``), not a
#: generated-name style.
PERSONA_NAME_SHAPES: tuple[str, ...] = ("realistic", "disposable")


def _parse_name_shape(raw: Any) -> str | None:
    """None/''/'default' -> None (realistic at the use site);
    'realistic'/'disposable' -> itself; anything else is a config
    error the owner hears about, never a silent default."""
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if text in ("", "default", "none"):
        return None
    if text not in PERSONA_NAME_SHAPES:
        raise ValueError(
            f"persona_name_shape must be one of {PERSONA_NAME_SHAPES} "
            f"or None (default realistic), got {raw!r}")
    return text

#: sentinel: "not passed" — distinct from an explicit ``None``
#: (unlimited), so an explicit owner choice beats kv/env.
UNSET: Any = object()


def _parse_cap(raw: Any) -> int | None:
    """Parse an owner cap value: None/0/'none'/'unlimited'/'' -> None
    (unlimited); a positive int -> itself. Anything else is a config
    error the owner should hear about, not a silent default."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError(f"max_accounts_per_service must be a positive "
                         f"int or None (unlimited), got {raw!r}")
    if isinstance(raw, int):
        if raw == 0:
            return None
        if raw < 0:
            raise ValueError(f"max_accounts_per_service must be a "
                             f"positive int or None (unlimited), got {raw!r}")
        return raw
    text = str(raw).strip().lower()
    if text in ("", "0", "none", "unlimited", "inf", "infinity"):
        return None
    try:
        value = int(text)
    except ValueError:
        raise ValueError(f"max_accounts_per_service must be a positive "
                         f"int or None (unlimited), got {raw!r}") from None
    return _parse_cap(value)


def _parse_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class AccountOwnerOptions:
    """The owner's standing choices for account creation.

    Classification (wave 58): every field is owner sovereignty /
    reliability configuration — none of it screens purpose or identity
    shape. Defaults impose NO artificial limit:

    * ``max_accounts_per_service=None`` — unlimited accounts per
      service. The owner may set a cap (1 = the old one-per-service
      behaviour, as their choice).
    * ``auto_confirm_personas=False`` — a drafted persona needs one
      explicit owner confirmation (sovereignty: a signup in a drafted
      name is an owner act). ``True`` is the owner's standing
      authorization: personas proceed without per-persona magic words.
    * ``allow_owner_contacts=False`` — persona signups do not burn the
      owner's real email/phone by accident (privacy/anti-hijack).
      ``True`` lifts that when the owner wants their own contacts used.
    """

    max_accounts_per_service: int | None = None
    auto_confirm_personas: bool = False
    allow_owner_contacts: bool = False
    #: Wave 59: standing additional-account default. False keeps the
    #: exactly-once reuse objective; True makes trial/provisioning
    #: take the fresh-persona additional-account route unless a
    #: per-call ``force_new_account=False`` says otherwise.
    force_new_account: bool = False
    #: Wave 59: standing persona name shape (None = realistic).
    persona_name_shape: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_accounts_per_service",
                           _parse_cap(self.max_accounts_per_service))
        object.__setattr__(self, "auto_confirm_personas",
                           _parse_bool(self.auto_confirm_personas))
        object.__setattr__(self, "allow_owner_contacts",
                           _parse_bool(self.allow_owner_contacts))
        object.__setattr__(self, "force_new_account",
                           _parse_bool(self.force_new_account))
        object.__setattr__(self, "persona_name_shape",
                           _parse_name_shape(self.persona_name_shape))

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_accounts_per_service": self.max_accounts_per_service,
            "auto_confirm_personas": self.auto_confirm_personas,
            "allow_owner_contacts": self.allow_owner_contacts,
            "force_new_account": self.force_new_account,
            "persona_name_shape": self.persona_name_shape,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> "AccountOwnerOptions":
        data = dict(data or {})
        return cls(
            max_accounts_per_service=data.get("max_accounts_per_service"),
            auto_confirm_personas=data.get("auto_confirm_personas", False),
            allow_owner_contacts=data.get("allow_owner_contacts", False),
            force_new_account=data.get("force_new_account", False),
            persona_name_shape=data.get("persona_name_shape"),
        )

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None,
                 ) -> "AccountOwnerOptions":
        env = os.environ if environ is None else environ
        return cls(
            max_accounts_per_service=_parse_cap(
                env.get(ENV_MAX_PER_SERVICE)),
            auto_confirm_personas=_parse_bool(
                env.get(ENV_AUTO_CONFIRM_PERSONAS)),
            allow_owner_contacts=_parse_bool(
                env.get(ENV_ALLOW_OWNER_CONTACTS)),
            force_new_account=_parse_bool(
                env.get(ENV_FORCE_NEW_ACCOUNT)),
            persona_name_shape=_parse_name_shape(
                env.get(ENV_PERSONA_NAME_SHAPE)),
        )


def resolve_account_owner_options(
    db: Database | None = None,
    *,
    owner_options: AccountOwnerOptions | Mapping[str, Any] | None = None,
    max_accounts_per_service: Any = UNSET,
    auto_confirm_personas: Any = UNSET,
    allow_owner_contacts: Any = UNSET,
    force_new_account: Any = UNSET,
    persona_name_shape: Any = UNSET,
    environ: Mapping[str, str] | None = None,
) -> AccountOwnerOptions:
    """Resolve standing owner options: explicit arguments win, then a
    whole ``owner_options`` value, then the persisted kv record
    (``accounts.owner_options``), then env, then the unlimited
    defaults. A broken kv read never wedges account creation — it
    falls through to env/defaults."""
    if isinstance(owner_options, AccountOwnerOptions):
        base = owner_options
    elif isinstance(owner_options, Mapping):
        base = AccountOwnerOptions.from_dict(owner_options)
    else:
        base = None
        if db is not None:
            try:
                stored = KVStore(db).get(OWNER_OPTIONS_KV_KEY)
                if isinstance(stored, Mapping) and stored:
                    base = AccountOwnerOptions.from_dict(stored)
            except Exception as exc:  # noqa: BLE001 - fall through
                _log.debug("owner options kv read failed: %s", exc)
        if base is None:
            base = AccountOwnerOptions.from_env(environ)
    overrides: dict[str, Any] = {}
    if max_accounts_per_service is not UNSET:
        overrides["max_accounts_per_service"] = _parse_cap(
            max_accounts_per_service)
    if auto_confirm_personas is not UNSET:
        overrides["auto_confirm_personas"] = _parse_bool(
            auto_confirm_personas)
    if allow_owner_contacts is not UNSET:
        overrides["allow_owner_contacts"] = _parse_bool(
            allow_owner_contacts)
    if force_new_account is not UNSET:
        overrides["force_new_account"] = _parse_bool(force_new_account)
    if persona_name_shape is not UNSET:
        overrides["persona_name_shape"] = _parse_name_shape(
            persona_name_shape)
    return _dc_replace(base, **overrides) if overrides else base


class MissingOwnerIdentity(NoMoralsError):
    """Raised when a flow needs an identity and the checkpoint
    carrying that request could not be created."""


# Canonical home is nomorals.core.checkpoints (slice 8, census #7);
# re-exported at the top of this module so existing imports keep working.


# Canonical home is nomorals.core.checkpoints (slice 8, census #7);
# re-exported at the top of this module so existing imports keep working.


@dataclass
class AccountCheckpoint:
    """A paused-for-human step in an account flow.

    ``resume_state`` carries everything needed to continue the flow
    (service, generated username/password, the owner's email) so a
    later process can pick up after the owner acts.
    """

    id: str
    kind: CheckpointKind
    title: str
    instructions: str
    service: str = ""
    state: CheckpointState = CheckpointState.PENDING
    created_at: float = 0.0
    updated_at: float = 0.0
    resolved_at: float | None = None
    resume_state: dict[str, Any] = field(default_factory=dict)
    result_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "title": self.title,
            "instructions": self.instructions,
            "service": self.service,
            "state": self.state.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "resolved_at": self.resolved_at,
            "resume_state": dict(self.resume_state),
            "result_note": self.result_note,
        }


class AccountCheckpointPending(NoMoralsError):
    """Raised to pause an account flow at a human checkpoint.

    Carries the checkpoint so the caller (or a later run) can resume
    with ``creator.resume_checkpoint(checkpoint.id)`` after the owner
    completes the step.
    """

    def __init__(self, checkpoint: AccountCheckpoint) -> None:
        self.checkpoint = checkpoint
        super().__init__(
            f"paused for human action [{checkpoint.id}]: {checkpoint.title} — "
            f"resume with `creator.resume_checkpoint({checkpoint.id!r})` "
            "after completing the step"
        )


class CheckpointStore(DatabaseCheckpointStore):
    """Persisted account-flow checkpoints, backed by the app database.

    Thin subclass of :class:`nomorals.core.checkpoints.DatabaseCheckpointStore`:
    same table, same row type, same public signatures as before the
    slice-8 unification — the shared SQL/lifecycle lives in the base.
    """

    TABLE = "account_checkpoints"
    INDEX_NAME = "idx_account_checkpoints_state"
    SCOPE_COLUMN = "service"
    SCOPE_COLUMN_DEF = "service TEXT NOT NULL DEFAULT ''"
    ROW_CLASS = AccountCheckpoint
    ERROR_CLASS = NoMoralsError
    ID_PREFIX = "achk"
    LOG_LABEL = "account checkpoint"
    MISSING_MESSAGE = "no account checkpoint {checkpoint_id!r}"

    def create(
        self,
        kind: CheckpointKind,
        title: str,
        instructions: str,
        *,
        service: str = "",
        resume_state: dict[str, Any] | None = None,
        ttl_seconds: float = 86400.0,
    ) -> AccountCheckpoint:
        cp = self._insert(
            service, kind, title, instructions,
            resume_state=resume_state, ttl_seconds=ttl_seconds,
        )
        _log.info("account checkpoint %s created: %s", cp.id, title)
        return cp

    def list_pending(self, service: str | None = None) -> list[AccountCheckpoint]:
        """Pending checkpoints (original signature: ``service``)."""
        return self._list_pending(service)


@dataclass
class CreatedAccount:
    """Result of an account creation attempt."""

    service: str
    username: str
    password: str
    email: str
    status: str  # "created", "failed"
    credential: Optional[Credential] = None
    notes: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


def generate_password(length: int = 24, *, symbols: bool = True) -> str:
    """Generate a cryptographically secure random password.

    Args:
        length: Password length
        symbols: Include special characters

    Returns:
        Random password string
    """
    alphabet = string.ascii_letters + string.digits
    if symbols:
        alphabet += "!@#$%^&*()-_=+"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_username(prefix: str = "nm", length: int = 8) -> str:
    """Generate a random username.

    Args:
        prefix: Username prefix
        length: Random suffix length

    Returns:
        Username string
    """
    suffix = "".join(
        secrets.choice(string.ascii_lowercase + string.digits)
        for _ in range(length)
    )
    return f"{prefix}_{suffix}"


# Notify hook: called as notify(title, instructions, checkpoint_id) whenever a
# flow pauses for the owner. Injected so this layer never imports the
# (higher-layer) notifier itself.
NotifyHook = Callable[[str, str, str], None]

# Injected CAPTCHA solver: takes a challenge dict
# {"kind", "sitekey", "page_url", "image_url", "image_bytes", "action",
#  "min_score"} and returns a result dict shaped like
# tools.captcha.SolveResult.to_dict():
# {"ok", "kind", "backend", "token", "text", "takeover", "elapsed_ms",
#  "detail"}.
# Injected (rather than imported) because accounts is L2 and the solver
# lives in tools (L4) — lower layers may not import higher ones. Build
# one with nomorals.tools.captcha.creator_solver_adapter().
CaptchaSolverFn = Callable[[dict[str, Any]], dict[str, Any]]


class AccountCreator:
    """Creates accounts on services with human-in-the-loop checkpoints.

    No default limit on accounts per service (owner cap optional —
    see :class:`AccountOwnerOptions`); the identity is the owner's
    choosing (recorded, supplied, or persona); human verification
    steps (CAPTCHA, email/phone verification) pause on a persisted
    checkpoint instead of being bypassed or faked.

    CAPTCHA policy: the injected ``captcha_solver`` is tried FIRST
    whenever a challenge is hit — it is ON by default. The owner is
    pinged only when the solver is disabled (``solver_enabled=False`` or
    ``NM_CAPTCHA_SOLVER=0``) or the solve fails. Every solve attempt is
    audit-logged by the solver itself.
    """

    #: Services that hand out throwaway addresses via API — routed to
    #: the disposable-email flow (no identity/cap bookkeeping: an
    #: address mint is not an account signup). Routing, not a gate:
    #: every other service name runs the generic creation flow.
    DISPOSABLE_EMAIL_SERVICES = frozenset({
        "guerrilla", "tempmail", "mailtm", "1secmail",
    })

    def __init__(
        self,
        vault: CredentialVault,
        browser_session: Any = None,
        *,
        db: Database | None = None,
        notify: NotifyHook | None = None,
        captcha_solver: CaptchaSolverFn | None = None,
        solver_enabled: bool | None = None,
        owner_options: AccountOwnerOptions | Mapping[str, Any] | None = None,
        max_accounts_per_service: Any = UNSET,
        auto_confirm_personas: Any = UNSET,
        allow_owner_contacts: Any = UNSET,
        force_new_account: Any = UNSET,
        persona_name_shape: Any = UNSET,
    ) -> None:
        self.vault = vault
        self.browser = browser_session
        self.db = db or vault.db
        self.checkpoints = CheckpointStore(self.db)
        self.notify = notify
        # Solver wiring (injected: accounts/L2 may not import tools/L4).
        # solver_enabled=None → NM_CAPTCHA_SOLVER env, default ON.
        self.captcha_solver = captcha_solver
        self._solver_enabled = solver_enabled
        self.owner_options = resolve_account_owner_options(
            self.db, owner_options=owner_options,
            max_accounts_per_service=max_accounts_per_service,
            auto_confirm_personas=auto_confirm_personas,
            allow_owner_contacts=allow_owner_contacts,
            force_new_account=force_new_account,
            persona_name_shape=persona_name_shape)
        self._owner_identity: dict[str, str] | None = None
        self._creation_history: list[CreatedAccount] = []
        _log.info("Account creator initialized")

    # ── owner identity ──────────────────────────────────────────

    #: kv_store key for the persisted owner identity bank.
    IDENTITY_KV_KEY = "accounts.owner_identity"

    def set_owner_identity(
        self,
        name: str,
        email: str,
        *,
        phone: str | None = None,
    ) -> dict[str, str]:
        """Record the owner's identity for account flows.

        Any name shape the owner chooses is recorded verbatim; signups
        prefer this identity when set, and a supplied/persona identity
        is used when the caller provides one. Replaces any previously
        recorded identity. Persisted to the database so it survives
        restarts (the profile bank).

        Raises:
            ValueError: If name or email is empty
        """
        name = (name or "").strip()
        email = (email or "").strip()
        if not name or not email:
            raise ValueError("owner identity requires a non-empty name and email")
        identity = {"name": name, "email": email}
        if phone:
            identity["phone"] = phone.strip()
        self._owner_identity = identity
        self._persist_identity(identity)
        _log.info("owner identity recorded for %s", email)
        return dict(identity)

    def get_owner_identity(self) -> dict[str, str] | None:
        """The recorded owner identity, or None if not set.

        Loads from the database on first access if not in memory.
        """
        if self._owner_identity:
            return dict(self._owner_identity)
        loaded = self._load_identity()
        if loaded:
            self._owner_identity = loaded
            return dict(loaded)
        return None

    # ── owner options / account cap ─────────────────────────────

    def set_owner_options(
        self,
        *,
        max_accounts_per_service: Any = UNSET,
        auto_confirm_personas: Any = UNSET,
        allow_owner_contacts: Any = UNSET,
        force_new_account: Any = UNSET,
        persona_name_shape: Any = UNSET,
    ) -> AccountOwnerOptions:
        """Set + persist the owner's standing account options.

        Only the fields passed change; ``max_accounts_per_service=None``
        clears any cap (unlimited). Persisted to kv_store so every
        later creator/driver/flow construction resolves the same
        standing choice."""
        self.owner_options = resolve_account_owner_options(
            owner_options=self.owner_options,
            max_accounts_per_service=max_accounts_per_service,
            auto_confirm_personas=auto_confirm_personas,
            allow_owner_contacts=allow_owner_contacts,
            force_new_account=force_new_account,
            persona_name_shape=persona_name_shape)
        if self.db is not None:
            try:
                KVStore(self.db).set(OWNER_OPTIONS_KV_KEY,
                                     self.owner_options.to_dict())
            except Exception as exc:  # noqa: BLE001 - best-effort
                _log.warning("could not persist owner options: %s", exc)
        return self.owner_options

    def existing_account_usernames(self, service: str) -> list[str]:
        """Distinct active account usernames held for ``service``.

        Counts ``account`` and ``password`` credentials by distinct
        username (provisioning registers a created account as a
        password login too — that is one account, not two). API keys,
        personas and disposable-email rows are not accounts."""
        seen: dict[str, str] = {}
        for cred in self._existing_active(service.strip().lower()):
            if (cred.credential_type or "") not in ("account", "password"):
                continue
            key = (cred.username or "").strip().lower()
            if key and key not in seen:
                seen[key] = cred.username
        return list(seen.values())

    def assert_account_cap(self, service: str,
                           *, existing: int | None = None) -> None:
        """Enforce the OWNER-configured per-service cap, if any.

        No cap set (the default) never refuses — a second account for
        a service is ordinary. With a cap, reaching it raises
        :class:`AccountExistsError` labelled owner-configured so the
        owner sees their own setting, not a standing policy."""
        cap = self.owner_options.max_accounts_per_service
        if cap is None:
            return
        count = (len(self.existing_account_usernames(service))
                 if existing is None else existing)
        if count >= cap:
            raise AccountExistsError(
                f"owner-configured cap reached for {service}: "
                f"max_accounts_per_service={cap} and {count} active "
                f"account(s) already exist — raise or clear the cap "
                f"(set_owner_options(max_accounts_per_service=None) "
                f"for unlimited) to create another",
                service=service, cap=cap, existing=count)

    def _persist_identity(self, identity: dict[str, str]) -> None:
        """Save the identity bank to kv_store (best-effort)."""
        if self.db is None:
            return
        try:
            KVStore(self.db).set(self.IDENTITY_KV_KEY, identity)
        except Exception as exc:  # noqa: BLE001 - persistence is best-effort
            _log.warning("could not persist owner identity: %s", exc)

    def _load_identity(self) -> dict[str, str] | None:
        """Load the identity bank from kv_store, or None.

        Returns partial identities too — the signup flow validates
        completeness when actually needed.
        """
        if self.db is None:
            return None
        try:
            data = KVStore(self.db).get(self.IDENTITY_KV_KEY)
            if data:
                if isinstance(data, dict) and (data.get("name") or data.get("email")):
                    out = {}
                    if data.get("name"):
                        out["name"] = str(data["name"])
                    if data.get("email"):
                        out["email"] = str(data["email"])
                    if data.get("phone"):
                        out["phone"] = str(data["phone"])
                    return out if out else None
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log.debug("could not load owner identity: %s", exc)
        return None

    def _require_owner_identity(
        self, service: str, username: str, password: str
    ) -> dict[str, str]:
        """Return the owner identity, pausing on a checkpoint if unset.

        Raises:
            AccountCheckpointPending: Owner must supply their identity
        """
        if self._owner_identity:
            return self._owner_identity
        cp = self._pause_for_human(
            CheckpointKind.IDENTITY,
            title=f"Identity needed for {service} account",
            instructions=(
                f"Creating a {service} account needs a name and "
                "email and none is recorded. Reply with your name "
                "and email and I'll continue."
            ),
            service=service,
            resume_state={
                "flow": "need_identity",
                "service": service,
                "username": username,
                "password": password,
            },
        )
        raise AccountCheckpointPending(cp)

    # ── CAPTCHA solver (tried first, human checkpoint is the fallback) ──

    def _solver_on(self) -> bool:
        """Is the CAPTCHA solver enabled? Explicit flag wins; otherwise
        the ``NM_CAPTCHA_SOLVER`` env var (default ON)."""
        if self._solver_enabled is not None:
            return self._solver_enabled
        return os.environ.get("NM_CAPTCHA_SOLVER", "1") != "0"

    def solve_captcha(self, challenge: dict[str, Any]) -> dict[str, Any]:
        """Run one challenge through the injected solver.

        ``challenge`` carries ``kind`` plus ``sitekey``/``page_url``/
        ``image_url``/``image_bytes``/``action``/``min_score`` as known.
        Returns the solver's result dict (``ok``, ``takeover``,
        ``token``/``text``, ``backend``, ``detail``). Every attempt is
        audit-logged by the solver itself.

        Raises:
            NoMoralsError: No solver injected, or the solver is disabled.
        """
        if self.captcha_solver is None:
            raise NoMoralsError(
                "no CAPTCHA solver injected — construct AccountCreator "
                "with captcha_solver=creator_solver_adapter()"
            )
        if not self._solver_on():
            raise NoMoralsError(
                "CAPTCHA solver is disabled "
                "(solver_enabled=False or NM_CAPTCHA_SOLVER=0)"
            )
        return self.captcha_solver(dict(challenge))

    def attempt_captcha_solve(
        self,
        *,
        kind: str,
        sitekey: str = "",
        page_url: str = "",
        image_url: str = "",
        image_bytes: bytes = b"",
        action: str = "",
        min_score: float = 0.3,
        service: str = "",
        resume_state: dict[str, Any] | None = None,
    ) -> str:
        """Try the solver first; fall back to a human checkpoint.

        This is the integration point for browser-driven ``_create_*``
        flows: when automation detects a CAPTCHA, call this instead of
        giving up. On success returns the solve token (or solved text
        for image captchas) so the flow can continue unattended.

        Only when the solver is unavailable/disabled or the solve fails
        does this persist a CAPTCHA checkpoint, ping the owner, and
        raise :class:`AccountCheckpointPending`.

        Raises:
            AccountCheckpointPending: Owner must solve it by hand.
        """
        result: dict[str, Any] | None = None
        if self.captcha_solver is not None and self._solver_on():
            try:
                result = self.solve_captcha({
                    "kind": kind,
                    "sitekey": sitekey,
                    "page_url": page_url,
                    "image_url": image_url,
                    "image_bytes": image_bytes,
                    "action": action,
                    "min_score": min_score,
                })
            except Exception as exc:  # noqa: BLE001 — fall back to human
                _log.warning("captcha solver raised, falling back to "
                             "human checkpoint: %s", exc)
                result = None

        if result and result.get("ok"):
            token = result.get("token") or result.get("text") or ""
            _log.info("captcha solved via %s backend",
                      result.get("backend", "unknown"))
            return token

        # Solver off, missing, or failed → the owner takes over.
        reason = "solver disabled" if not self._solver_on() else (
            "solver unavailable" if self.captcha_solver is None
            else f"solver failed: {(result or {}).get('detail', 'unknown')}"
        )
        state = dict(resume_state or {})
        state.update({
            "flow": "captcha_takeover",
            "service": service,
            "kind": kind,
            "sitekey": sitekey,
            "page_url": page_url,
        })
        cp = self._pause_for_human(
            CheckpointKind.CAPTCHA,
            title=f"CAPTCHA needs a human hand ({service or 'signup'})",
            instructions=(
                f"The automated solver could not clear this one "
                f"({reason}). The one step only you can do: "
                f"complete the CAPTCHA at "
                f"{page_url or 'the signup page'} — then tell me, "
                "and the flow continues from here."
            ),
            service=service,
            resume_state=state,
        )
        raise AccountCheckpointPending(cp)

    # ── checkpoint plumbing ─────────────────────────────────────

    def _pause_for_human(
        self,
        kind: CheckpointKind,
        title: str,
        instructions: str,
        *,
        service: str = "",
        resume_state: dict[str, Any] | None = None,
        ttl_seconds: float = 86400.0,
    ) -> AccountCheckpoint:
        """Persist a checkpoint and ping the owner. Returns the checkpoint;
        callers raise AccountCheckpointPending with it."""
        cp = self.checkpoints.create(
            kind, title, instructions,
            service=service,
            resume_state=resume_state,
            ttl_seconds=ttl_seconds,
        )
        if self.notify is not None:
            try:
                self.notify(title, instructions, cp.id)
            except Exception as e:
                _log.warning("owner notify hook failed: %s", e)
        return cp

    def get_pending_checkpoints(
        self, service: str | None = None
    ) -> list[AccountCheckpoint]:
        """List checkpoints still waiting on the owner."""
        return self.checkpoints.list_pending(service)

    def cancel_checkpoint(
        self, checkpoint_id: str, note: str = ""
    ) -> AccountCheckpoint:
        """Cancel a pending checkpoint (abandons the flow)."""
        return self.checkpoints.cancel(checkpoint_id, note)

    def resume_checkpoint(
        self,
        checkpoint_id: str,
        note: str = "",
        *,
        owner_name: str | None = None,
        owner_email: str | None = None,
    ) -> CreatedAccount | AccountCheckpoint:
        """Continue a flow after the owner completed the human step.

        * identity checkpoints: supply ``owner_name``/``owner_email``
          (or set identity beforehand); records the identity and returns
          the resolved checkpoint — rerun the original ``create_account``
          call to continue.
        * account-creation checkpoints: resolves the checkpoint, stores
          the new account's credentials in the vault, and returns the
          :class:`CreatedAccount`.

        Raises:
            NotFound: Unknown checkpoint id
            NoMoralsError: Checkpoint is not pending
        """
        cp = self.checkpoints.get(checkpoint_id)
        resume_state = dict(cp.resume_state)
        flow = resume_state.get("flow")

        if flow == "need_identity":
            if owner_email:
                self.set_owner_identity(owner_name or "", owner_email)
            elif not self.get_owner_identity():
                raise MissingOwnerIdentity(
                    "owner identity still missing — call "
                    "set_owner_identity(name, email) first or pass "
                    "owner_name=/owner_email= to resume_checkpoint"
                )
            resolved = self.checkpoints.resolve(checkpoint_id, note)
            _log.info("identity checkpoint %s resolved; rerun create_account",
                      checkpoint_id)
            return resolved

        if flow == "account_create":
            resolved = self.checkpoints.resolve(checkpoint_id, note)
            account = self.finalize_account(
                resume_state["service"],
                resume_state["username"],
                resume_state["password"],
                email=resume_state.get("email", ""),
                checkpoint_id=resolved.id,
                verification_note=note,
            )
            return account

        # Unknown flow: just resolve and hand the checkpoint back.
        return self.checkpoints.resolve(checkpoint_id, note)

    # ── disposable email (fully automated) ──────────────────────

    async def create_email_account(
        self,
        *,
        provider: str = "guerrilla",
        username: str | None = None,
    ) -> CreatedAccount:
        """Create a disposable email account (no human step needed).

        Args:
            provider: Email provider (guerrilla, tempmail, mailtm, 1secmail)
            username: Desired username (generated if not provided)

        Returns:
            CreatedAccount with the address (status "created" or "failed")
        """
        username = username or generate_username("bot")
        password = generate_password()

        try:
            if provider == "guerrilla":
                return await self._create_guerrilla_email(username)
            elif provider == "tempmail":
                return await self._create_tempmail(username)
            elif provider == "mailtm":
                return await self._create_mailtm_email(username)
            elif provider == "1secmail":
                return await self._create_1secmail_email(username)
            return CreatedAccount(
                service=f"email_{provider}",
                username=username,
                password=password,
                email=f"{username}@{provider}.com",
                status="failed",
                notes=f"Unknown provider: {provider}",
            )
        except Exception as e:
            _log.error("Failed to create email account: %s", e)
            return CreatedAccount(
                service=f"email_{provider}",
                username=username,
                password=password,
                email="",
                status="failed",
                notes=str(e),
            )

    async def _create_guerrilla_email(self, username: str) -> CreatedAccount:
        """Create a Guerrilla Mail disposable email account.

        Guerrilla Mail provides temporary email addresses via API.
        No password needed - just get an address and check inbox.
        """
        import json
        import urllib.request

        api_url = "https://api.guerrillamail.com/ajax.php"
        req = urllib.request.Request(
            f"{api_url}?f=get_email_address",
            headers={"User-Agent": "NoMorals-Bot/1.0"},
        )

        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode())
                email = data.get("email_addr", f"{username}@guerrillamail.com")
        except Exception as e:
            _log.warning("Guerrilla Mail API failed, using fallback: %s", e)
            email = f"{username}@guerrillamail.com"

        cred = self.vault.store(
            service="email_guerrilla",
            username=email,
            password="",  # No password for Guerrilla Mail
            credential_type="disposable_email",
            tags=["email", "disposable"],
            metadata={"provider": "guerrilla"},
        )

        account = CreatedAccount(
            service="email_guerrilla",
            username=email,
            password="",
            email=email,
            status="created",
            credential=cred,
            notes="Disposable email - no password needed, check inbox via API",
        )
        self._creation_history.append(account)
        return account

    async def _create_tempmail(self, username: str) -> CreatedAccount:
        """Create a TempMail address via tempmail.plus (no-key REST API).

        The inbox is address-derived — no signup call needed — so the
        address is usable immediately and pollable via
        :meth:`tempmail_inbox` / :meth:`check_disposable_inbox`.
        """
        import asyncio
        import re
        import secrets
        import urllib.parse

        local = re.sub(r"[^a-z0-9._-]", "", (username or "").lower())[:24]
        if len(local) < 3:
            local = "devon" + secrets.token_hex(4)
        email = f"{local}@mailto.plus"
        # verify the API is reachable before storing the credential
        try:
            loop = asyncio.get_running_loop()
            data = await loop.run_in_executor(
                None, self._tempmail_request,
                "/api/mails?email=" + urllib.parse.quote(email))
            if not data.get("result", True):
                raise RuntimeError("tempmail.plus rejected the address")
        except Exception as exc:  # noqa: BLE001 - provider down, report it
            _log.warning("tempmail.plus address check failed: %s", exc)
            return CreatedAccount(
                service="email_tempmail",
                username=email,
                password="",
                email="",
                status="failed",
                notes=f"tempmail.plus error: {exc}",
            )

        cred = self.vault.store(
            service="email_tempmail",
            username=email,
            password="",
            credential_type="disposable_email",
            tags=["email", "disposable"],
            metadata={"provider": "tempmail"},
        )

        account = CreatedAccount(
            service="email_tempmail",
            username=email,
            password="",
            email=email,
            status="created",
            credential=cred,
            notes="Disposable email via tempmail.plus (no-key API)"
                  " - poll inbox with check_disposable_inbox",
        )
        self._creation_history.append(account)
        return account

    # -- tempmail.plus (real REST API, no key needed) -------------------

    _TEMPMAILPLUS_API = "https://tempmail.plus"

    def _tempmail_request(self, path: str,
                          timeout: float = 15) -> dict:
        """Synchronous tempmail.plus API call (called from async via executor)."""
        import json
        import urllib.request
        req = urllib.request.Request(
            f"{self._TEMPMAILPLUS_API}{path}",
            headers={"User-Agent": "Devon/1.0",
                     "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
        return json.loads(body) if body.strip() else {}

    def tempmail_inbox(self, address: str, limit: int = 10) -> list[dict]:
        """Poll a tempmail.plus inbox. Returns newest-first message dicts."""
        import urllib.parse
        try:
            data = self._tempmail_request(
                "/api/mails?email=" + urllib.parse.quote(address or ""))
        except Exception as exc:  # noqa: BLE001 - poll never crashes
            _log.warning("tempmail.plus inbox poll failed: %s", exc)
            return []
        if not data.get("result", True):
            return []
        out = []
        for m in (data.get("mail_list") or [])[:limit]:
            out.append({
                "id": m.get("mail_id"),
                "from": m.get("from_mail", ""),
                "subject": m.get("subject", ""),
                "date": m.get("time", ""),
                "intro": "",
            })
        return out

    def tempmail_read(self, address: str,
                      message_id: str | int) -> dict:
        """Fetch one full tempmail.plus message (body included)."""
        import urllib.parse
        try:
            data = self._tempmail_request(
                f"/api/mails/{message_id}?email="
                + urllib.parse.quote(address or ""))
        except Exception as exc:  # noqa: BLE001
            _log.warning("tempmail.plus message read failed: %s", exc)
            return {}
        if not data.get("result", True):
            return {}
        return {
            "id": data.get("mail_id", message_id),
            "from": data.get("from_mail") or data.get("from", ""),
            "subject": data.get("subject", ""),
            "date": data.get("date", ""),
            "text": data.get("text", ""),
            "html": data.get("html", ""),
        }

    # -- mail.tm (real REST API, no key needed) ---------------------

    _MAILTM_API = "https://api.mail.tm"

    def _mailtm_request(self, method: str, path: str,
                        payload: dict | None = None,
                        token: str | None = None,
                        timeout: float = 15) -> dict:
        """Synchronous mail.tm API call (called from async via executor)."""
        import json
        import urllib.request
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {
            "User-Agent": "Devon/1.0",
            "Accept": "application/json",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(
            f"{self._MAILTM_API}{path}", data=data,
            headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
        return json.loads(body) if body.strip() else {}

    async def _create_mailtm_email(self, username: str) -> CreatedAccount:
        """Create a mail.tm disposable address via their public REST API.

        Full lifecycle: pick a domain -> create account -> fetch a JWT
        token.  The token is stored in the vault metadata so the inbox
        can be polled later without re-authenticating.
        """
        import asyncio
        import secrets

        loop = asyncio.get_running_loop()
        try:
            domains = await loop.run_in_executor(
                None, self._mailtm_request, "GET", "/domains")
            members = domains.get("hydra:member") or []
            domain = next((d.get("domain") for d in members
                           if d.get("isActive")), None)
            if not domain:
                raise RuntimeError("mail.tm returned no active domains")
            address = f"{username}@{domain}".replace(" ", "").lower()
            password = secrets.token_urlsafe(20)

            acc = await loop.run_in_executor(
                None, self._mailtm_request, "POST", "/accounts",
                {"address": address, "password": password})
            account_id = acc.get("id")
            if not account_id:
                raise RuntimeError(
                    f"mail.tm account creation failed: {str(acc)[:120]}")
            tok = await loop.run_in_executor(
                None, self._mailtm_request, "POST", "/token",
                {"address": address, "password": password})
            jwt = tok.get("token", "")
        except Exception as exc:  # noqa: BLE001 - provider down, report it
            _log.warning("mail.tm account creation failed: %s", exc)
            return CreatedAccount(
                service="email_mailtm",
                username=username,
                password="",
                email="",
                status="failed",
                notes=f"mail.tm error: {exc}",
            )

        cred = self.vault.store(
            service="email_mailtm",
            username=address,
            password=password,
            credential_type="disposable_email",
            tags=["email", "disposable"],
            metadata={"provider": "mailtm", "account_id": account_id,
                      "jwt": jwt},
        )
        account = CreatedAccount(
            service="email_mailtm",
            username=address,
            password=password,
            email=address,
            status="created",
            credential=cred,
            notes="Disposable email via mail.tm (API) - poll inbox with check_disposable_inbox",
        )
        self._creation_history.append(account)
        return account

    def mailtm_inbox(self, address: str, password: str,
                     limit: int = 10) -> list[dict]:
        """Poll a mail.tm inbox. Returns newest-first message dicts."""
        tok = self._mailtm_request(
            "POST", "/token", {"address": address, "password": password})
        jwt = tok.get("token", "")
        if not jwt:
            return []
        data = self._mailtm_request("GET", "/messages", token=jwt)
        out = []
        for m in (data.get("hydra:member") or [])[:limit]:
            out.append({
                "id": m.get("id"),
                "from": (m.get("from") or {}).get("address", ""),
                "subject": m.get("subject", ""),
                "date": m.get("createdAt", ""),
                "intro": m.get("intro", ""),
            })
        return out

    def mailtm_read(self, address: str, password: str,
                    message_id: str) -> dict:
        """Fetch one full mail.tm message (body included)."""
        tok = self._mailtm_request(
            "POST", "/token", {"address": address, "password": password})
        jwt = tok.get("token", "")
        if not jwt:
            return {}
        return self._mailtm_request("GET", f"/messages/{message_id}",
                                    token=jwt)

    # -- 1secmail (simple GET API, no key) --------------------------

    _ONEC_API = "https://www.1secmail.com/api/v1/"

    def _1secmail_get(self, params: dict,
                      timeout: float = 15) -> Any:
        """GET against the 1secmail API, returns parsed JSON."""
        import json
        import urllib.parse
        import urllib.request
        qs = urllib.parse.urlencode(params)
        req = urllib.request.Request(
            f"{self._ONEC_API}?{qs}",
            headers={"User-Agent": "Mozilla/5.0 (Devon/1.0)"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    async def _create_1secmail_email(self, username: str) -> CreatedAccount:
        """Mint a 1secmail address.  No registration call needed — any
        login@domain on their domain list is instantly receivable; the
        address is reserved here and stored so the inbox can be polled.
        """
        import asyncio

        loop = asyncio.get_running_loop()
        try:
            domains = await loop.run_in_executor(
                None, self._1secmail_get, {"action": "getDomainList"})
            if not isinstance(domains, list) or not domains:
                raise RuntimeError("1secmail returned no domains")
            domain = domains[0]
            login = username.replace(" ", "").lower() or "devon"
            address = f"{login}@{domain}"
        except Exception as exc:  # noqa: BLE001 - provider down
            _log.warning("1secmail setup failed: %s", exc)
            return CreatedAccount(
                service="email_1secmail",
                username=username,
                password="",
                email="",
                status="failed",
                notes=f"1secmail error: {exc}",
            )

        cred = self.vault.store(
            service="email_1secmail",
            username=address,
            password="",
            credential_type="disposable_email",
            tags=["email", "disposable"],
            metadata={"provider": "1secmail", "login": login,
                      "domain": domain},
        )
        account = CreatedAccount(
            service="email_1secmail",
            username=address,
            password="",
            email=address,
            status="created",
            credential=cred,
            notes="Disposable email via 1secmail (API) - poll inbox with check_disposable_inbox",
        )
        self._creation_history.append(account)
        return account

    def onec_inbox(self, login: str, domain: str,
                   limit: int = 10) -> list[dict]:
        """Poll a 1secmail inbox. Returns newest-first message dicts."""
        try:
            msgs = self._1secmail_get({
                "action": "getMessages", "login": login, "domain": domain})
        except Exception:  # noqa: BLE001
            return []
        out = []
        for m in (msgs or [])[:limit]:
            if isinstance(m, dict):
                out.append({
                    "id": m.get("id"),
                    "from": m.get("from", ""),
                    "subject": m.get("subject", ""),
                    "date": m.get("date", ""),
                })
        return out

    def onec_read(self, login: str, domain: str, message_id: int) -> dict:
        """Fetch one full 1secmail message (body included)."""
        try:
            return self._1secmail_get({
                "action": "readMessage", "login": login,
                "domain": domain, "id": message_id}) or {}
        except Exception:  # noqa: BLE001
            return {}

    # -- unified disposable inbox -----------------------------------

    def check_disposable_inbox(self, credential: Credential,
                               limit: int = 10) -> list[dict]:
        """Poll the inbox for a stored disposable-email credential.

        Dispatches on the credential metadata provider.  Returns a list
        of message dicts (id/from/subject/date/intro).  Sync — cheap
        enough to call from command handlers.
        """
        meta = credential.metadata or {}
        provider = str(meta.get("provider", ""))
        try:
            if provider == "mailtm":
                return self.mailtm_inbox(
                    credential.username, credential.password or "",
                    limit=limit)
            if provider == "1secmail":
                return self.onec_inbox(
                    str(meta.get("login", "")),
                    str(meta.get("domain", "")), limit=limit)
            if provider == "guerrilla":
                return self._guerrilla_inbox(
                    str(meta.get("sid_token", "")), limit=limit)
            if provider == "tempmail":
                return self.tempmail_inbox(credential.username,
                                           limit=limit)
        except Exception as exc:  # noqa: BLE001 - inbox poll never crashes
            _log.warning("inbox poll failed for %s: %s", provider, exc)
        return []

    def _guerrilla_inbox(self, sid_token: str,
                         limit: int = 10) -> list[dict]:
        """Poll a Guerrilla Mail inbox via their API."""
        import json
        import urllib.request
        if not sid_token:
            return []
        url = (f"https://api.guerrillamail.com/ajax.php?f=get_email_list"
               f"&offset=0&sid_token={sid_token}")
        req = urllib.request.Request(
            url, headers={"User-Agent": "Devon/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        out = []
        for m in (data.get("list") or [])[:limit]:
            if isinstance(m, dict):
                out.append({
                    "id": m.get("mail_id"),
                    "from": m.get("mail_from", ""),
                    "subject": m.get("mail_subject", ""),
                    "date": m.get("mail_date", ""),
                    "intro": m.get("mail_excerpt", ""),
                })
        return out

    # -- temporary SMS numbers --------------------------------------

    def get_temp_number(self, country: str = "us",
                        provider: str = "simcodes") -> dict:
        """Grab a free temporary phone number for SMS verification.

        Returns a dict with number/masked/country/inbox_id/provider.
        Use :meth:`poll_sms_code` to wait for the verification code.
        """
        from .temp_sms import grab_number

        return grab_number(country=country, provider=provider)

    def get_temp_number_cascade(
        self,
        country: str = "us",
        providers: tuple[str, ...] | None = None,
    ) -> dict:
        """Grab a temp number, cascading across providers.

        Tries each provider (then fallback countries) until one yields
        a usable number.  Probe-gated providers self-check and are
        skipped when unavailable.  Returns ``{"status": "ok", ...}`` or
        ``{"status": "failed", "notes": ...}`` when every source is
        exhausted.
        """
        from .temp_sms import CASCADE_PROVIDERS, grab_number_cascade

        return grab_number_cascade(
            country=country, providers=providers or CASCADE_PROVIDERS)

    def poll_sms_code(self, number_info: dict, *,
                      sender_hint: str = "",
                      timeout: float = 180) -> str:
        """Wait for an SMS verification code on a temp number.

        ``number_info`` is the dict returned by :meth:`get_temp_number`.
        Returns the code or "" on timeout.
        """
        from .temp_sms import wait_code

        return wait_code(number_info, sender_hint=sender_hint,
                         timeout=timeout)

    # -- temporary email addresses ----------------------------------

    def get_temp_email(self, provider: str = "1secmail") -> dict:
        """Grab a free temporary email address for verification.

        Returns a dict with address/login/domain/provider/token.
        Use :meth:`poll_email_code` to wait for the verification code.
        """
        from .temp_mail import grab_address

        a = grab_address(provider=provider)
        return {"address": a.address, "login": a.login, "domain": a.domain,
                "provider": a.provider, "token": a.token}

    def get_temp_email_cascade(
        self,
        providers: tuple[str, ...] | None = None,
    ) -> dict:
        """Grab a temp email, cascading across providers."""
        from .temp_mail import CASCADE_PROVIDERS, grab_address_cascade

        a = grab_address_cascade(
            providers=list(providers) if providers else CASCADE_PROVIDERS)
        return {"address": a.address, "login": a.login, "domain": a.domain,
                "provider": a.provider, "token": a.token}

    def poll_email_code(self, email_info: dict, *,
                        sender_hint: str = "",
                        timeout: float = 180) -> str:
        """Wait for a verification email and return the extracted code.

        ``email_info`` is the dict returned by :meth:`get_temp_email`.
        Returns the code or "" on timeout.
        """
        from .temp_mail import TempAddress, wait_code

        addr = TempAddress(
            address=email_info.get("address", ""),
            login=email_info.get("login", ""),
            domain=email_info.get("domain", ""),
            provider=email_info.get("provider", "1secmail"),
            token=email_info.get("token", ""))
        return wait_code(addr, sender_hint=sender_hint,
                         timeout_s=timeout) or ""

    # ── account creation (human-in-the-loop) ────────────────────

    def _existing_active(self, service: str) -> list[Credential]:
        return self.vault.list_all(service=service, active_only=True)

    async def create_account(
        self,
        service: str,
        *,
        username: str | None = None,
        email: str | None = None,
        identity: Mapping[str, Any] | None = None,
        password: str | None = None,
        **kwargs: Any,
    ) -> CreatedAccount:
        """Start an account creation flow for a service.

        No default limit on accounts per service: a second account is
        allowed unless the owner set ``max_accounts_per_service`` and
        it is reached (:class:`AccountExistsError`, owner-configured
        label). ``identity`` may supply any name/email shape the owner
        chooses (``{"name": ..., "email": ...}``); without it the
        recorded owner identity is preferred, and with neither the
        flow pauses for the owner to supply one. When automation hits
        a CAPTCHA, the
        injected solver is tried FIRST (ON by default) — only if it is
        disabled or fails does the flow pause on a checkpoint and raise
        :class:`AccountCheckpointPending`. Resume with
        :meth:`resume_checkpoint` after the owner completes the step,
        which stores the credentials in the vault and returns the
        :class:`CreatedAccount`.

        Args:
            service: Service name (github, gmail, twitter, ...) or a
                disposable provider (guerrilla, tempmail)
            username: Desired username (generated if omitted)
            email: Email to use (supplied identity's, else the recorded
                owner identity's)
            identity: Caller-supplied identity of any shape
                (``name``/``email``/``phone``) — persona, owner, or
                anything else the owner chooses
            password: Password (generated if omitted)

        Raises:
            AccountExistsError: The owner-configured per-service cap
                is already reached
            AccountCheckpointPending: Paused for the owner's human step
            ValueError: ``service`` is not a non-empty string
            TypeError: a provided ``username``/``email``/``password`` is not a string
        """
        if not isinstance(service, str) or not service.strip():
            raise ValueError(f"service must be a non-empty string, got {service!r}")
        for label, value in (("username", username), ("email", email),
                             ("password", password)):
            if value is not None and not isinstance(value, str):
                raise TypeError(f"{label} must be a string, got {type(value).__name__}")
        service = service.strip().lower()
        if service in self.DISPOSABLE_EMAIL_SERVICES or service.startswith("email_"):
            provider = service.replace("email_", "", 1)
            return await self.create_email_account(
                provider=provider, username=username
            )

        # Owner-configured cap only — unlimited by default, so an
        # existing account never refuses a second one on its own.
        self.assert_account_cap(service)

        username = username or generate_username()
        password = password or generate_password()

        # Identity: supplied (any shape) wins, then the explicit
        # email, then the recorded owner identity; with none of those
        # the flow pauses for the owner rather than guessing a name.
        supplied = dict(identity or {})
        if email:
            owner_email = email
        elif supplied.get("email"):
            owner_email = str(supplied["email"])
        else:
            recorded = self._require_owner_identity(
                service, username, password)
            owner_email = recorded["email"]

        flow = self._flow_for(service)
        cp = self._pause_for_human(
            flow["kind"],
            title=flow["title"].format(service=service, username=username),
            instructions=flow["instructions"].format(
                service=service,
                username=username,
                email=owner_email,
                password=password,
            ),
            service=service,
            resume_state={
                "flow": "account_create",
                "service": service,
                "identity_name": str(supplied.get("name") or ""),
                "username": username,
                "password": password,
                "email": owner_email,
            },
        )
        raise AccountCheckpointPending(cp)

    @staticmethod
    def _flow_for(service: str) -> dict[str, Any]:
        """Human-step definition per service."""
        flows: dict[str, dict[str, Any]] = {
            "github": {
                "kind": CheckpointKind.CAPTCHA,
                "title": "Create GitHub account {username}",
                "instructions": (
                    "the one step only you can do: create the GitHub "
                    "account as {username} with email {email} at "
                    "https://github.com/signup, solving its CAPTCHA "
                    "and email verification as you go (a strong "
                    "password was generated for the vault — use it, "
                    "or pick your own). Tell me the final username "
                    "when it's created — I'll store the credentials "
                    "in the vault and continue."
                ),
            },
            "gmail": {
                "kind": CheckpointKind.PHONE_2FA,
                "title": "Create Gmail account {username}",
                "instructions": (
                    "the one step only you can do: complete Gmail's "
                    "phone verification for {username} at "
                    "https://accounts.google.com/signup — give it a "
                    "number that can receive the code (or ask me: "
                    "`/trial sms` grabs a temp number and "
                    "`/trial sms code` watches its inbox for it). "
                    "Tell me the final address when it's created — "
                    "I'll store it in the vault and continue."
                ),
            },
            "twitter": {
                "kind": CheckpointKind.EMAIL_VERIFY,
                "title": "Create X/Twitter account {username}",
                "instructions": (
                    "the one step only you can do: complete X's "
                    "email/phone verification for {username} "
                    "<{email}> at https://twitter.com/i/flow/signup. "
                    "Tell me the final handle when it's created — "
                    "I'll store the credentials in the vault and "
                    "continue."
                ),
            },
        }
        return flows.get(service, {
            "kind": CheckpointKind.MANUAL_STEP,
            "title": "Signup page needed for {service} account {username}",
            "instructions": (
                "the one step only you can do: tell me the signup "
                "page for {service} — I have no signup URL for it, "
                "so I cannot drive the signup for {email} myself "
                "yet. Send the URL and I'll drive the signup from "
                "there and store the credentials in the vault."
            ),
        })

    def finalize_account(
        self,
        service: str,
        username: str,
        password: str,
        **kwargs: Any,
    ) -> CreatedAccount:
        """Store an account's credentials in the vault after the human
        steps are done.

        Args:
            service: Service name
            username: Account username
            password: Account password
            **kwargs: email, checkpoint_id (resolved if pending),
                verification_note, and extra metadata

        Returns:
            CreatedAccount with status "created"
        """
        email = kwargs.get("email", "")
        checkpoint_id = kwargs.get("checkpoint_id")
        if checkpoint_id:
            try:
                cp = self.checkpoints.get(checkpoint_id)
                if cp.state == CheckpointState.PENDING:
                    self.checkpoints.resolve(
                        checkpoint_id,
                        kwargs.get("verification_note", ""),
                    )
            except NotFound:
                _log.warning("finalize_account: checkpoint %s not found",
                             checkpoint_id)

        metadata = {
            k: v for k, v in kwargs.items()
            if k not in ("email", "checkpoint_id", "verification_note")
        }

        cred = self.vault.store(
            service=service,
            username=username,
            password=password,
            credential_type="account",
            tags=[service, "account"],
            metadata=metadata,
        )

        account = CreatedAccount(
            service=service,
            username=username,
            password=password,
            email=email,
            status="created",
            credential=cred,
            notes="Account finalized and stored",
        )
        self._creation_history.append(account)
        _log.info("Finalized account: %s/%s", service, username)
        return account

    def get_creation_history(self) -> list[CreatedAccount]:
        """History of completed account creations (and disposable emails)."""
        return self._creation_history.copy()
