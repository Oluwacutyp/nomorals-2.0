"""Trial flow: research a platform, create account(s), save their
credentials, and deliver them to the owner on whatever channels are live.

Two paths:
- ``start``: research what a signup needs (no automation, just intel).
- ``assist``: browser-assisted signup via AccountCreator — as many
  accounts per service as the owner wants (no default cap; only the
  owner's own ``max_accounts_per_service`` limits, labelled as such),
  identity of the owner's choosing (recorded owner identity, a
  supplied name, or a persona of any name shape), human-in-the-loop
  checkpoints for CAPTCHA/verification. Persona confirmation is owner
  sovereignty: per-persona confirmation, or the owner's standing
  authorization (``auto_confirm_personas``) bypassing it. Exactly-once
  stays for a single in-flight creation flow per service (owner may
  allow parallel same-service assists). The owner stays in control;
  the bot drives the form-filling.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Callable

from ...core.errors import ToolError
from ...core.ids import new_short_id
from ...core.limits import register_cap
from ...core.logging_setup import get_logger
from ...storage.kv import KVStore
from .failures import record_failure
from .identity import TrialIdentityBinder, is_binder_draft
from .vault import TrialVault

_log = get_logger(__name__)

__all__ = ["TrialFlow", "active_delivery_platforms", "new_id"]

#: delivery order — the owner said "WhatsApp if linked or Telegram, or both".
_DELIVERY_ORDER = ("whatsapp", "telegram")

#: max concurrent background assist runs — browser signups are heavy.
#: Registered cap (slice 32); the env knob wins when set, else the
#: profile tuning value (``assist_max_inflight``), else this constant
#: as the fallback default. 0 = unlimited (no semaphore at all).
_ASSIST_MAX_INFLIGHT = register_cap(
    "NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT", 2, area="agents",
    what="most concurrent background assist runs (0 = unlimited)",
    protective=False)


def _assist_max_inflight() -> int:
    import os

    from ...core.limits import cap_value
    from ...core.profiles import profile_value
    # Env knob wins when set (cap_value re-reads env per call, so a
    # knob change after import still takes effect); otherwise the
    # profile tuning value; otherwise the registered default.
    if os.environ.get("NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT",
                      "").strip():
        return cap_value("NM_AGENTS_TRIAL_ASSIST_MAX_INFLIGHT",
                         _ASSIST_MAX_INFLIGHT)
    return int(profile_value("assist_max_inflight", _ASSIST_MAX_INFLIGHT))

#: terminal assist-run states.  Any row in ``trial_assist_runs`` whose
#: state is *not* in this set was in flight when the process died and
#: gets marked ``interrupted`` + reported on the next boot.
_ASSIST_TERMINAL_STATES = frozenset({"done", "failed", "interrupted"})

#: durable assist-run state — the table is created here (IF NOT EXISTS)
#: and again in the migrations so fresh and upgraded DBs both have it.
_ASSIST_RUNS_DDL = """
CREATE TABLE IF NOT EXISTS trial_assist_runs (
    run_id     TEXT PRIMARY KEY,
    platform   TEXT NOT NULL DEFAULT '',
    chat_key   TEXT NOT NULL DEFAULT '',
    started    REAL NOT NULL DEFAULT 0,
    state      TEXT NOT NULL DEFAULT '',
    note       TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_trial_assist_runs_state
    ON trial_assist_runs(state);
"""

#: terminal runs older than this are pruned on load — status history,
#: not an archive.
_ASSIST_RUN_TTL = 7 * 24 * 3600

#: terminal sms-watch states.  Any row in ``trial_sms_watches`` whose
#: state is *not* in this set was watching when the process died and
#: gets resumed (deadline still ahead) or closed as timed-out on the
#: next boot — never silently dropped.
_SMS_WATCH_TERMINAL_STATES = frozenset({"done", "timeout", "interrupted"})

#: durable sms-watch state — the table is created here (IF NOT EXISTS)
#: and again in the migrations so fresh and upgraded DBs both have it.
_SMS_WATCHES_DDL = """
CREATE TABLE IF NOT EXISTS trial_sms_watches (
    watch_id    TEXT PRIMARY KEY,
    number      TEXT NOT NULL DEFAULT '',
    number_info TEXT NOT NULL DEFAULT '',
    chat_key    TEXT NOT NULL DEFAULT '',
    started     REAL NOT NULL DEFAULT 0,
    deadline    REAL NOT NULL DEFAULT 0,
    timeout     REAL NOT NULL DEFAULT 0,
    state       TEXT NOT NULL DEFAULT '',
    code        TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    updated_at  REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_trial_sms_watches_state
    ON trial_sms_watches(state);
"""

#: terminal watches older than this are pruned on load — watch history,
#: not an archive.
_SMS_WATCH_TTL = 7 * 24 * 3600


def _runs_table(db: Any):
    """The seam-backed trial_assist_runs table (Mongo P3), or None on
    the SQLite default, where the native statements run unchanged."""
    if db is None:
        return None
    from ...storage.rowstore import attached_rows
    return attached_rows(db, "trial_assist_runs")


def _watches_table(db: Any):
    """The seam-backed trial_sms_watches table (Mongo P3), or None on
    the SQLite default, where the native statements run unchanged."""
    if db is None:
        return None
    from ...storage.rowstore import attached_rows
    return attached_rows(db, "trial_sms_watches")

#: kv_store key where the latest grabbed temp number is stashed so
#: ``/trial sms code`` can poll it without the owner pasting JSON around.
TEMP_SMS_KV_KEY = "trial.temp_sms"

#: process-local confirmation gate for disposable-persona signups (see
#: TrialFlow._confirmation_gate).  A restart drops pending
#: confirmations; ``/trial confirm`` then honestly reports the token as
#: unknown instead of misfiring.
_CONFIRM_GATE = None

#: secret-free trial action audit log, under the trial home dir.  Every
#: credential-touching action (assist launch/complete, save, deliver,
#: delete, sms watch start/finish) appends one JSON line: timestamp,
#: action, platform, outcome — never the secret itself.
_TRIAL_AUDIT_LOG = "trial_audit.jsonl"

#: kv_store key prefix where ``start`` stashes its research plan so a
#: later ``assist`` can pick up the discovered signup URL instead of
#: re-researching from zero.
_PLAN_KV_PREFIX = "trial.plan."


def _format_sms_poll_result(info: dict[str, Any], code: str,
                            timeout: float) -> str:
    """One phrasing for a finished SMS poll, blocking or background."""
    number = info.get("masked") or info.get("number") or "?"
    if code:
        return f"📩 verification code: {code}"
    return (
        f"no code arrived on {number} within {timeout:.0f}s — "
        "the site may not have sent one yet. "
        "try again: /trial sms code"
    )


def active_delivery_platforms(gateway: Any) -> list[str]:
    """Platforms that are running in this session, in delivery order.

    ``local`` is excluded (the owner is already there); unknown keys are
    skipped. Returns e.g. ``["whatsapp", "telegram"]``.
    """
    if gateway is None:
        return []
    try:
        status = gateway.status()
    except Exception as exc:  # noqa: BLE001
        record_failure("flow.active_delivery_platforms", exc)
        return []
    out = []
    for name in _DELIVERY_ORDER:
        info = status.get(name)
        if isinstance(info, dict) and info.get("running_in_session"):
            out.append(name)
    return out


class TrialFlow:
    """Owns the vault and the delivery of one trial account's credentials."""

    def __init__(self, context: Any, *, sender: Callable[[str, str, str], Any] | None = None,
                 gateway: Any = None,
                 owner_options: Any = None,
                 max_accounts_per_service: Any = None,
                 auto_confirm_personas: Any = None,
                 allow_owner_contacts: Any = None,
                 allow_parallel_same_service: bool = False) -> None:
        self.context = context
        self.settings = getattr(context, "settings", None)
        self.db = getattr(context, "db", None)
        home = getattr(self.settings, "home", "~/.nomorals") if self.settings else "~/.nomorals"
        self._trial_home = home
        self.vault = TrialVault(home)
        # Owner standing options: explicit arguments win, then the
        # persisted kv record, then env, then unlimited defaults.
        # ``max_accounts_per_service=None`` here means "resolve" —
        # pass owner_options with a None cap to force unlimited.
        from ...accounts.creator import (
            UNSET, resolve_account_owner_options)

        self.owner_options = resolve_account_owner_options(
            self.db, owner_options=owner_options,
            max_accounts_per_service=(
                UNSET if max_accounts_per_service is None
                else max_accounts_per_service),
            auto_confirm_personas=(
                UNSET if auto_confirm_personas is None
                else auto_confirm_personas),
            allow_owner_contacts=(
                UNSET if allow_owner_contacts is None
                else allow_owner_contacts))
        #: exactly-once per in-flight service flow by default; the
        #: owner may allow parallel same-service assists.
        self.allow_parallel_same_service = bool(
            allow_parallel_same_service)
        # sender(platform, chat_key, text) -> SendResult-like; injected for tests.
        self._sender = sender
        #: live chat gateway for background-run reports; resolved from the
        #: context when not passed explicitly.
        self.gateway = gateway
        # bounded background assist runs (browser signups are heavy);
        # 0 = unlimited, so no semaphore exists at all then.
        _assist_cap = _assist_max_inflight()
        self._assist_sem = (threading.Semaphore(_assist_cap)
                            if _assist_cap else None)
        self._assist_lock = threading.Lock()
        #: run_id -> {platform, chat_key, started, state, note}
        self._assist_runs: dict[str, dict[str, Any]] = {}
        # durable assist-run state: runs survive a bot restart so the
        # owner can still see what happened and get the report.
        self._ensure_assist_runs_table()
        self._load_assist_runs()
        self._maybe_recover_assist_runs()
        # durable sms-watch state: same treatment — a restart must not
        # silently swallow a background verification-code watch.
        self._sms_lock = threading.Lock()
        #: watch_id -> {number, number_info, chat_key, started,
        #:              deadline, timeout, state, code, note}
        self._sms_watches: dict[str, dict[str, Any]] = {}
        self._ensure_sms_watches_table()
        self._load_sms_watches()
        self._maybe_recover_sms_watches()

    # one recovery pass per process — the first TrialFlow use after boot
    # marks in-flight runs interrupted and reports them; later instances
    # just read the (now terminal) rows.
    _assist_recovery_done: bool = False

    # one sms-watch recovery pass per process — the first TrialFlow use
    # after boot resumes live watches / closes expired ones; later
    # instances just read the rows.
    _sms_recovery_done: bool = False

    # ── research (what a single signup needs) ────────────────────────────────
    def start(self, platform: str) -> str:
        """Research a platform so the owner can complete a signup."""
        platform = (platform or "").strip()
        if not platform:
            raise ToolError("usage: /trial start <platform>")
        engine = self._search_engine()
        lines = [f"trial account plan for: {platform}"]
        lines.append("your details or a persona, you finish the signup in the browser.")
        try:
            report = engine.run(f"{platform} create account sign up required details",
                                mode="quick", pages=2)
            summary = (report.get("summary") or "").strip()
            if summary:
                lines.append("")
                lines.append("what they usually ask for:")
                lines.append(summary[:1200])
        except Exception as exc:  # noqa: BLE001 - research is best-effort
            lines.append(f"(research note: {exc})")
        lines.append("")
        lines.append("when you've signed up, store it with:")
        lines.append(f"  /trial save {platform} <login> <password>")
        lines.append("then I'll send it to you on WhatsApp and/or Telegram.")
        lines.append("")
        lines.append("want me to drive the signup instead? use:")
        lines.append(f"  /trial assist {platform}")
        text = "\n".join(lines)
        # Stash the plan so a later /trial assist can pick up the
        # discovered signup URL instead of re-researching from zero.
        self._stash_plan(platform, text)
        return text

    def _stash_plan(self, platform: str, text: str) -> None:
        """Persist a research plan for the research→execute handoff."""
        if self.db is None:
            return
        try:
            KVStore(self.db).set(
                f"{_PLAN_KV_PREFIX}{platform.strip().lower()}",
                {"platform": platform.strip().lower(),
                 "plan": text, "saved_at": time.time()},
            )
        except Exception as exc:  # noqa: BLE001 - stash is best-effort
            record_failure("flow._stash_plan", exc)
            _log.debug("trial plan stash failed for %s", platform)

    def _load_plan(self, platform: str) -> dict[str, Any]:
        if self.db is None:
            return {}
        try:
            data = KVStore(self.db).get(
                f"{_PLAN_KV_PREFIX}{platform.strip().lower()}")
            return data if isinstance(data, dict) else {}
        except Exception as exc:  # noqa: BLE001
            record_failure("flow._load_plan", exc)
        return {}

    @staticmethod
    def _plan_signup_url(plan: dict[str, Any]) -> str:
        """Extract a likely signup URL from a stashed research plan."""
        import re

        text = str(plan.get("plan") or "")
        for match in re.finditer(r"https?://[^\s)\"'<>]+", text):
            url = match.group(0).rstrip(".,;")
            low = url.lower()
            if any(k in low for k in ("signup", "sign-up", "register",
                                      "join", "create-account")):
                return url
        return ""

    def assist(self, platform: str, *, chat_key: str = "",
               auto_yes: bool = False, name: str | None = None,
               name_shape: str | None = None,
               use_persona: bool = False,
               force_new_account: bool | None = None) -> str:
        """Browser-assisted signup via AccountCreator — actually launched.

        As many accounts per service as the owner wants: an existing
        account never refuses another unless the owner's own
        ``max_accounts_per_service`` cap is reached (refusal labelled
        owner-configured). The signup runs on a bounded background
        thread (at most ``_ASSIST_MAX_INFLIGHT`` at once — reliability,
        owner-tunable, 0 = unlimited) and the outcome is reported back
        to the owner's chat. Returns immediately with a truthful status.

        Identity: the recorded owner identity when set (unless
        ``use_persona`` / ``name`` says otherwise); otherwise a persona
        of the chosen name shape (``name`` verbatim, ``name_shape``
        realistic/disposable/owner label) — fresh when an account
        already exists, so the additional account is distinct. A
        drafted persona proceeds on explicit confirmation
        (``/trial confirm <token>``), immediately with auto_yes=True
        (--yes), or under the owner's standing authorization
        (``auto_confirm_personas``) with no per-persona magic words.
        """
        platform = (platform or "").strip()
        if not platform:
            raise ToolError("usage: /trial assist <platform> [--yes]")
        # Wave 59 standing owner defaults (chat words): a per-call
        # value wins; otherwise the owner's saved config applies.
        if name_shape is None:
            name_shape = self.owner_options.persona_name_shape
        if force_new_account is None:
            force_new_account = self.owner_options.force_new_account
        if force_new_account:
            # Additional account: fresh persona, never the recorded
            # owner identity reused for a second signup.
            use_persona = True
        try:
            from ...accounts.creator import AccountCreator  # noqa: F401
            from ...accounts.identity_bank import (  # noqa: F401
                IdentityBank, render_persona_card)
        except Exception as exc:  # noqa: BLE001
            return f"account automation unavailable: {exc}"
        # Owner-configured cap only — unlimited by default.
        state, existing = self._existing_accounts(platform)
        refusal = self._cap_refusal(platform, state, existing)
        if refusal:
            return refusal
        identity = self._owner_identity()
        persona_id = ""
        if use_persona or name or name_shape or \
                not identity.get("name") or not identity.get("email"):
            persona, gen = self._generate_disposable_identity(
                platform, fresh=bool(existing) or bool(force_new_account),
                name=name, name_shape=name_shape)
            persona_id = gen["persona_id"]
            identity = {
                "name": gen["name"],
                "email": gen["email"],
                "disposable": gen["disposable"],
                "persona_id": persona_id,
            }
            if not auto_yes and \
                    not self.owner_options.auto_confirm_personas:
                gate = self._confirmation_gate()
                token = gate.request(
                    subject=f"trial signup: {platform}",
                    card=render_persona_card(persona, platform),
                    payload={"platform": platform,
                             "persona_id": persona_id,
                             "chat_key": chat_key or ""},
                )
                return (
                    f"{render_persona_card(persona, platform)}\n\n"
                    f"to proceed: `/trial confirm {token}`\n"
                    f"or rerun: `/trial assist {platform} --yes`\n"
                    "to use your own details instead:\n"
                    "  /identity set name <your name>\n"
                    "  /identity set email <your email>"
                )
            # auto_yes / standing authorization IS the confirmation.
        return self._launch_assist(platform, chat_key=chat_key,
                                   identity=identity, persona_id=persona_id)

    def _cap_refusal(self, platform: str, state: str,
                     existing: list[tuple[str, str]]) -> str | None:
        """The owner-configured-cap refusal, or None to proceed.

        No cap set (default) never refuses — existing accounts and
        unverifiable vaults alike (a locked vault still stops the
        launch itself, as a credential matter). With a cap set, an
        unverifiable count fails closed: the owner's own cap cannot
        be honoured on a guess."""
        cap = self.owner_options.max_accounts_per_service
        if cap is None:
            return None
        if state == "unknown" and len(existing) < cap:
            self._audit("assist_refused", platform,
                        "could not verify account count for owner cap")
            return (
                f"couldn't verify how many accounts already exist for "
                f"{platform}, and your owner-configured cap "
                f"(max_accounts_per_service={cap}) can't be checked on "
                "a guess.\n"
                "  a vault could not be checked (no owner credential "
                "could open it, or a vault read failed).\n"
                "  unlock the personal vault (owner seal, power key, or "
                "NM_VAULT_PASSPHRASE) so it can be checked, then retry — "
                "or clear the cap for unlimited accounts.")
        if len(existing) >= cap:
            source, login = existing[0]
            self._audit("assist_refused", platform,
                        f"owner cap reached ({source} vault)")
            return (
                f"owner-configured cap reached for {platform}: "
                f"max_accounts_per_service={cap} and {len(existing)} "
                f"active account(s) already exist (e.g. {source} vault, "
                f"login: {login}).\n"
                "  raise or clear the cap to create another account, or:\n"
                f"  /trial send {platform}   — redeliver the credentials\n"
                f"  /trial rm {platform}     — remove it, then retry assist"
            )
        return None

    def confirm_signup(self, token: str, *, chat_key: str = "") -> str:
        """Redeem a ``/trial confirm <token>`` — the explicit go-ahead for
        a drafted disposable persona.  One-shot: the token dies here."""
        token = (token or "").strip()
        if not token:
            return "usage: /trial confirm <token>"
        gate = self._confirmation_gate()
        # The `/trial confirm <token>` command itself is the owner's
        # explicit yes — record it on the gate, then one-shot redeem.
        if not gate.confirm(token, "yes"):
            return (
                "unknown or expired confirmation token — nothing was "
                "started. Rerun `/trial assist <platform>` for a fresh "
                "identity draft.")
        payload = gate.consume(token)
        if not payload:
            return (
                "unknown or expired confirmation token — nothing was "
                "started. Rerun `/trial assist <platform>` for a fresh "
                "identity draft.")
        platform = payload.get("platform", "")
        # Re-fetch the exact persona the owner confirmed (same name the
        # warning card showed) instead of a "(disposable persona)"
        # placeholder.
        _, gen = self._generate_disposable_identity(
            platform, persona_id=payload.get("persona_id", ""))
        return self._launch_assist(
            platform,
            chat_key=chat_key or payload.get("chat_key", ""),
            identity={"name": gen["name"],
                      "email": gen["email"],
                      "disposable": gen["disposable"],
                      "persona_id": gen["persona_id"]},
            persona_id=gen["persona_id"],
        )

    def _personal_vault(self):
        """Open the PERSONAL (accounts) vault through the one unlock
        path — any owner credential (seal, power key, or the legacy
        NM_VAULT_PASSPHRASE) opens it (Pass 4's ruling, via
        :func:`nomorals.accounts.vault.open_vault`).

        This is the accounts vault only: the trial vault
        (``self.vault``, :class:`TrialVault`) is a separate store with
        its own key and is never opened through here.

        Raises:
            VaultLockedError: no available owner credential could
                open the vault; the message names every source
                checked.
        """
        from ...accounts.vault import open_vault

        return open_vault(self.db, context=self.context, actor="trial")

    def _existing_accounts(
        self, platform: str,
    ) -> tuple[str, list[tuple[str, str]]]:
        """Existing accounts for a service, across both vaults.

        Returns ``(state, [(vault_source, login), ...])``:

        * ``"found"`` — at least one completed account (trial vault
          entry that is not a binder draft, and/or personal-vault
          ``account``/``password`` credentials, deduped by login so
          the same account in both vaults counts once).
        * ``"none"`` — both vaults checked, no account.
        * ``"unknown"`` — a vault could not be checked, so the count
          is UNPROVEN. Only an owner-configured cap cares: with no
          cap, unknown never refuses (see :meth:`_cap_refusal`).

        Binder identity drafts are not accounts and never count.
        """
        key = (platform or "").strip().lower()
        if not key:
            return ("unknown", [])
        found: dict[str, tuple[str, str]] = {}
        unknown = False
        try:
            entries = self.vault.get_all(key)
        except Exception as exc:  # noqa: BLE001 - indeterminate
            record_failure("flow._existing_account.trial_vault", exc)
            entries = []
            unknown = True
        for entry in entries:
            if entry.get("unreadable"):
                unknown = True
            elif is_binder_draft(entry, key):
                pass  # identity draft awaiting signup, not an account
            else:
                login = str(entry.get("login") or "?")
                found[login.strip().lower()] = ("trial", login)
        if self.db is None:
            unknown = True
        else:
            try:
                vault = self._personal_vault()
                for cred in vault.list_all(service=key, active_only=True):
                    if (getattr(cred, "credential_type", "") or "") \
                            not in ("account", "password"):
                        continue
                    login = str(getattr(cred, "username", "?") or "?")
                    found.setdefault(login.strip().lower(),
                                     ("accounts", login))
            except Exception as exc:  # noqa: BLE001 - indeterminate
                record_failure(
                    "flow._existing_account.personal_vault", exc)
                _log.debug("trial existing-account check failed for %s",
                           key)
                unknown = True
        if unknown:
            # Count is a floor, not the total — an owner cap must
            # fail closed on it; no-cap callers still see `existing`.
            return ("unknown", list(found.values()))
        if found:
            return ("found", list(found.values()))
        return ("none", [])

    def _existing_account(
        self, platform: str,
    ) -> tuple[str, tuple[str, str] | None]:
        """Compat tri-state view of :meth:`_existing_accounts`:
        ``(state, first (source, login) | None)``."""
        state, existing = self._existing_accounts(platform)
        return (state, existing[0] if existing else None)

    def _launch_assist(self, platform: str, *, chat_key: str,
                       identity: dict[str, str], persona_id: str = "",
                       supersedes: str = "") -> str:
        """Start the background assist run. The confirmation gate has
        already been passed by the caller (card + /trial confirm, or
        --yes); a resume re-drive carries the owner's action as the
        go-ahead."""
        from ...accounts.vault import VaultLockedError

        try:
            self._personal_vault()
        except VaultLockedError as exc:
            return str(exc)
        # Owner-configured cap only (unlimited by default): an
        # existing account never refuses an additional one.
        state, existing = self._existing_accounts(platform)
        refusal = self._cap_refusal(platform, state, existing)
        if refusal:
            return refusal
        # Exactly-once for ONE in-flight creation flow per service:
        # the vault checks above only see COMPLETED accounts — a drive
        # still in flight has stored nothing yet, so without this
        # guard a repeat launch (repeat command, second confirmed
        # token, resume re-drive) double-submits the same signup.
        # The owner may allow parallel same-service assists
        # (allow_parallel_same_service) for distinct accounts.
        inflight = (None if self.allow_parallel_same_service
                    else self._inflight_assist_run(platform))
        if inflight is not None:
            self._audit("assist_refused", platform,
                        "signup already in progress")
            return (
                f"already driving a signup for {platform} — one is in "
                "progress right now, and a second launch would race it "
                "and double-submit.\n"
                "  check status: /trial status\n"
                "  I'll report here when the running one finishes."
            )
        if (self._assist_sem is not None
                and not self._assist_sem.acquire(blocking=False)):
            return (
                f"already driving {_assist_max_inflight()} assisted signups — "
                "wait for one to finish, then try again. "
                "check status: /trial status"
            )
        run_id = new_id()
        with self._assist_lock:
            self._assist_runs[run_id] = {
                "platform": platform.lower(),
                "chat_key": chat_key or "",
                "started": time.time(),
                "state": "starting",
                "note": "",
            }
        # durable before the thread starts — a restart from here on
        # still reports the run instead of swallowing it.
        self._persist_assist_run(run_id)
        thread = threading.Thread(
            target=self._assist_run,
            args=(run_id, platform, chat_key, dict(identity), persona_id,
                  supersedes),
            name=f"trial-assist-{platform.lower()[:20]}",
            daemon=True,
        )
        thread.start()
        self._audit("assist_start", platform, f"run {run_id}")
        return (
            f"assisted signup for {platform} — started.\n"
            f"identity: {identity.get('name')} <{identity.get('email')}>\n"
            "I'm driving the whole signup myself — forms, CAPTCHA solver, "
            "email + SMS verification. I'll ping you only if I get genuinely "
            "stuck.\n"
            "check status: /trial status"
        )

    def resume(self, checkpoint_id: str, *, note: str = "",
               chat_key: str = "") -> str:
        """Continue a paused account flow from chat: ``/trial resume <id>``.

        The phone-side counterpart of ``nm account resume --id``: after the
        owner completes the human step (solves the CAPTCHA, finishes the
        manual signup), one chat message continues the flow — no SSH, no
        CLI. Returns a truthful status either way.
        """
        checkpoint_id = (checkpoint_id or "").strip()
        if not checkpoint_id:
            return "usage: /trial resume <checkpoint-id>"
        try:
            from ...accounts.creator import (
                AccountCheckpoint,
                AccountCheckpointPending,
                AccountCreator,
                CreatedAccount,
            )
            from ...accounts.vault import VaultLockedError
            from ...core.errors import NotFound
        except Exception as exc:  # noqa: BLE001
            return f"account automation unavailable: {exc}"

        try:
            vault = self._personal_vault()
        except VaultLockedError as exc:
            return str(exc)
        creator = AccountCreator(vault, db=self.db,
                                 owner_options=self.owner_options)
        try:
            cp = creator.checkpoints.get(checkpoint_id)
        except NotFound:
            return f"no checkpoint {checkpoint_id!r} — check /trial status"
        if cp.state.value != "pending":
            return (f"checkpoint {checkpoint_id} is already {cp.state.value} "
                    f"({cp.title}) — nothing to resume")
        identity = self._owner_identity()
        try:
            result = creator.resume_checkpoint(
                checkpoint_id, note,
                owner_name=identity.get("name") or None,
                owner_email=identity.get("email") or None)
        except AccountCheckpointPending as pending:
            nxt = pending.checkpoint
            return (
                "⏸️ still paused — one more human step:\n\n"
                f"**{nxt.title}**\n{nxt.instructions}\n\n"
                f"When you're done: `/trial resume {nxt.id}`"
            )
        except Exception as exc:  # noqa: BLE001 - truthful report
            _log.exception("trial resume %s failed", checkpoint_id)
            return f"❌ resume failed: {exc}"

        if isinstance(result, CreatedAccount):
            return (
                f"✅ account ready — {result.service}, username: "
                f"{result.username}"
                + (f", email: {result.email}" if result.email else "")
                + ". Credentials are stored in the vault."
            )
        if isinstance(result, AccountCheckpoint):
            flow = (result.resume_state or {}).get("flow", "")
            service = result.service or (result.resume_state or {}).get(
                "service", "")
            if flow in ("captcha_takeover",) and service:
                # The human step is done; the dead browser session is not
                # coming back — re-drive the signup automatically instead
                # of asking the owner to type another command.
                retry = self.assist(service, chat_key=chat_key)
                return (
                    f"✅ human step recorded ({result.title}).\n\n"
                    f"Re-driving the signup automatically:\n{retry}"
                )
            if flow == "signup_wall":
                # Owner acted on a genuinely-stuck signup — re-drive it
                # with the same persona, linked to the previous attempt.
                resume_state = result.resume_state or {}
                attempt_id = resume_state.get("attempt_id", "")
                persona_id = ""
                if attempt_id and self.db is not None:
                    try:
                        from ...accounts.signup_driver import (
                            SignupAttemptStore)
                        from ...accounts.identity_bank import IdentityBank

                        prev = SignupAttemptStore(self.db).get(attempt_id)
                        persona_id = prev.persona_id
                        service = service or prev.service
                    except Exception as exc:  # noqa: BLE001
                        record_failure("flow.resume.prev_attempt", exc)
                retry = self._launch_assist(
                    service or "unknown", chat_key=chat_key,
                    identity={"name": "(disposable persona)",
                              "email": "(temp address minted at signup)",
                              "disposable": "true",
                              "persona_id": persona_id},
                    persona_id=persona_id, supersedes=attempt_id)
                return (
                    f"✅ human step recorded ({result.title}).\n\n"
                    f"Re-driving the signup automatically:\n{retry}"
                )
            if flow == "need_identity":
                if not service:
                    return "✅ identity recorded."
                # Identity is on record now — re-drive the signup
                # automatically, like the captcha/wall branches above,
                # instead of handing the owner the command to re-run.
                retry = self.assist(service, chat_key=chat_key)
                return (
                    "✅ identity recorded.\n\n"
                    f"Re-driving the signup automatically:\n{retry}")
            return f"✅ checkpoint resolved: {result.title}"
        return f"✅ resumed {checkpoint_id}"

    def _assist_run_persona(self, run_id: str, platform: str,
                              chat_key: str, creator, vault,
                              persona_id: str, supersedes: str = "") -> str:
        """Drive the whole signup for a disposable persona.

        Confirmation was already collected (card + ``/trial confirm`` or
        ``--yes``), so ``confirmed=True`` here is the code-level gate.
        The owner's real contacts are passed as the invariant set — the
        driver fails closed if the flow would touch them.
        """
        import asyncio

        from ...accounts.identity_bank import IdentityBank
        from ...accounts.signup_driver import (
            SignupAttemptStore,
            SignupDriver,
            render_attempt_summary,
        )

        bank = IdentityBank(db=self.db, vault=vault)
        persona = bank.get(persona_id) or bank.get_or_mint(platform)
        attempts = SignupAttemptStore(self.db)

        def _local_slider_attempt(tab: Any, page_url: str = "") -> Any:
            # Composition-root wiring: the driver's local captcha
            # attempt is the browser layer's in-session slider solver.
            from ...browser.slider_solver import try_local_slider_solve
            return try_local_slider_solve(tab, page_url)

        driver = SignupDriver(
            creator,
            attempts,
            notify=lambda t, b, aid: self._notify_owner(t, b, chat_key),
            page_factory=self._trial_page_factory,
            slider_solve=_local_slider_attempt,
        )
        # Research→execute handoff: if /trial start already found the
        # signup URL, hand it to the driver instead of guessing.
        signup_url = self._plan_signup_url(self._load_plan(platform))
        attempt = asyncio.run(driver.adrive(
            service=platform,
            persona=persona,
            confirmed=True,
            owner_contacts=self._owner_contacts(),
            supersedes=supersedes,
            **({"signup_url": signup_url} if signup_url else {}),
        ))
        return (
            f"✅ {attempt.service} account ready — credentials are in the "
            f"vault.\n{render_attempt_summary(attempt)}"
        )

    def _assist_run(self, run_id: str, platform: str, chat_key: str,
                    identity: dict[str, str], persona_id: str = "",
                    supersedes: str = "") -> None:
        """Background body of :meth:`assist`.

        Disposable-persona path (``persona_id`` set): drives the WHOLE
        signup via :class:`SignupDriver` — form fill, CAPTCHA solver,
        temp-mail + temp-SMS verification — pinging the owner only when
        genuinely stuck.  Owner-identity path: the legacy
        ``AccountCreator`` flow with their own details.
        """
        self._set_assist_run_state(run_id, "running")
        note = ""
        ok = False
        try:
            import asyncio

            from ...accounts.creator import (
                AccountCheckpointPending,
                AccountCreator,
                AccountExistsError,
            )
            from ...tools.captcha import creator_solver_adapter

            vault = self._personal_vault()
            creator = AccountCreator(
                vault,
                db=self.db,
                owner_options=self.owner_options,
                captcha_solver=creator_solver_adapter(
                    settings=getattr(self.context, "settings", None)),
            )
            if persona_id:
                note = self._assist_run_persona(
                    run_id, platform, chat_key, creator, vault, persona_id,
                    supersedes=supersedes)
            else:
                account = asyncio.run(
                    creator.create_account(
                        platform, email=identity.get("email")))
                note = (
                    f"✅ {account.service} account ready — "
                    f"username: {account.username}, email: {account.email}. "
                    "Credentials are stored in the vault."
                )
            ok = True
        except AccountExistsError as exc:
            note = f"ℹ️ {exc}"
            ok = True
        except AccountCheckpointPending as pending:
            cp = pending.checkpoint
            note = (
                "⏸️ signup needs you — I drove it as far as I could:\n\n"
                f"**{cp.title}**\n{cp.instructions}\n\n"
                f"When you're done, just say: `/trial resume {cp.id}`\n"
                f"(or on the machine: `nm account resume --id {cp.id}`)"
            )
            ok = True
        except Exception as exc:  # noqa: BLE001 - the report must go out
            _log.exception("trial assist run %s failed", run_id)
            note = f"❌ assisted signup for {platform} failed: {exc}"
        finally:
            if self._assist_sem is not None:
                self._assist_sem.release()
            try:
                from ...storage.db import release_thread_connection

                release_thread_connection(self.db)
            except Exception:  # noqa: BLE001 - cleanup is best-effort
                pass
        with self._assist_lock:
            self._assist_runs[run_id].update(
                state="done" if ok else "failed", note=note)
        self._persist_assist_run(run_id)
        if ok and "⏸️" in note:
            outcome = "paused_for_human"
        else:
            outcome = "done" if ok else "failed"
        self._audit("assist_finish", platform, f"run {run_id}: {outcome}")
        _finish_hints = {
            "paused_for_human": {"actionable": True},
            "failed": {"failed": True},
            "done": {"notice": True},
        }.get(outcome, {"notice": True})
        _finish_hints["subject"] = f"trial assist {platform}"
        self._notify_owner(f"trial assist — {platform}", note, chat_key,
                           alert_hints=_finish_hints)

    # ── durable assist-run state ──────────────────────────────────────────
    #
    # Background signups outlive the chat turn that started them; the
    # rows in ``trial_assist_runs`` outlive the process.  A restart can
    # never silently swallow a run: anything not in a terminal state is
    # marked ``interrupted`` and reported once via the durable notifier.

    def _inflight_assist_run(self, platform: str) -> dict[str, Any] | None:
        """The live (non-terminal) assist run for ``platform``, if any.

        The runtime builds a fresh TrialFlow per command, so this first
        merges run rows other instances persisted — an in-flight signup
        started by an earlier command still counts.  Terminal runs
        (done/failed/interrupted) never block a fresh launch.
        """
        key = (platform or "").strip().lower()
        if not key:
            return None
        self._load_assist_runs()
        with self._assist_lock:
            for run in self._assist_runs.values():
                if (run.get("platform") or "").lower() == key and \
                        run.get("state") not in _ASSIST_TERMINAL_STATES:
                    return dict(run)
        return None

    def _ensure_assist_runs_table(self) -> None:
        if self.db is None:
            return
        try:
            self.db.executescript(_ASSIST_RUNS_DDL)
        except Exception as exc:  # noqa: BLE001 - table is best-effort
            record_failure("flow._ensure_assist_runs_table", exc)
            _log.debug("trial assist runs table unavailable")

    def _set_assist_run_state(self, run_id: str, state: str,
                              note: str = "") -> None:
        with self._assist_lock:
            run = self._assist_runs.get(run_id)
            if run is None:
                return
            run["state"] = state
            if note:
                run["note"] = note
        self._persist_assist_run(run_id)

    def _persist_assist_run(self, run_id: str) -> None:
        """Write one run row. Never holds the lock while touching the DB."""
        if self.db is None:
            return
        with self._assist_lock:
            run = dict(self._assist_runs.get(run_id, {}))
        if not run:
            return
        try:
            runs = _runs_table(self.db)
            if runs is not None:
                runs.put({
                    "run_id": run_id,
                    "platform": str(run.get("platform", "")),
                    "chat_key": str(run.get("chat_key", "")),
                    "started": float(run.get("started", 0) or 0),
                    "state": str(run.get("state", "")),
                    "note": str(run.get("note", ""))[:2000],
                    "updated_at": time.time()})
            else:
                self.db.execute(
                    "INSERT OR REPLACE INTO trial_assist_runs"
                    " (run_id, platform, chat_key, started, state, note,"
                    " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (run_id, str(run.get("platform", "")),
                     str(run.get("chat_key", "")),
                     float(run.get("started", 0) or 0),
                     str(run.get("state", "")),
                     str(run.get("note", ""))[:2000], time.time()),
                )
        except Exception as exc:  # noqa: BLE001 - persistence is best-effort
            record_failure("flow._persist_assist_run", exc)
            _log.debug("trial assist run persist failed for %s", run_id)

    def _load_assist_runs(self) -> None:
        """Reload persisted runs; prune terminal runs older than the TTL."""
        if self.db is None:
            return
        runs = _runs_table(self.db)
        try:
            if runs is not None:
                rows = runs.all()
                rows.sort(key=lambda r: r.get("started") or 0)
            else:
                rows = self.db.query(
                    "SELECT run_id, platform, chat_key, started, state, note"
                    " FROM trial_assist_runs ORDER BY started")
        except Exception as exc:  # noqa: BLE001
            record_failure("flow._load_assist_runs.query", exc)
            return
        cutoff = time.time() - _ASSIST_RUN_TTL
        terminal = ", ".join(f"'{s}'"
                             for s in sorted(_ASSIST_TERMINAL_STATES))
        with self._assist_lock:
            for row in rows or []:
                rid = str(row.get("run_id") or "")
                if not rid or rid in self._assist_runs:
                    continue
                self._assist_runs[rid] = {
                    "platform": str(row.get("platform") or ""),
                    "chat_key": str(row.get("chat_key") or ""),
                    "started": float(row.get("started") or 0),
                    "state": str(row.get("state") or ""),
                    "note": str(row.get("note") or ""),
                }
        try:
            if runs is not None:
                runs.delete_where({
                    "started": {"$lt": cutoff},
                    "state": {"$in": sorted(_ASSIST_TERMINAL_STATES)}})
            else:
                self.db.execute(
                    "DELETE FROM trial_assist_runs WHERE started < ?"
                    f" AND state IN ({terminal})",
                    (cutoff,),
                )
        except Exception as exc:  # noqa: BLE001 - pruning is best-effort
            record_failure("flow._load_assist_runs.prune", exc)
            _log.debug("trial assist run prune failed")

    def _maybe_recover_assist_runs(self) -> None:
        """One recovery pass per process, on first use after boot."""
        cls = type(self)
        if cls._assist_recovery_done:
            return
        cls._assist_recovery_done = True
        try:
            recovered = cls.recover_interrupted_runs(self.context,
                                                     self.gateway)
        except Exception:  # noqa: BLE001 - recovery must not break init
            _log.exception("trial assist recovery failed")
            return
        if recovered:
            # keep the in-memory view consistent with the rows just
            # marked interrupted in the DB.
            with self._assist_lock:
                for item in recovered:
                    run = self._assist_runs.get(item.get("run_id", ""))
                    if run is not None and run.get("state") not in (
                            _ASSIST_TERMINAL_STATES):
                        run["state"] = "interrupted"
                        run["note"] = (
                            "⚠️ interrupted by a bot restart — rerun: "
                            f"/trial assist {run.get('platform') or '?'}")

    @classmethod
    def recover_interrupted_runs(
        cls, context: Any, gateway: Any = None
    ) -> list[dict[str, Any]]:
        """Mark in-flight runs as interrupted and report them. Never raises.

        Called once per process (first TrialFlow use, plus the runtime
        startup hook) so a restart never silently swallows a background
        signup.  Each interrupted run gets a terminal ``interrupted``
        state and one honest report through the durable notifier — even
        with no live gateway the row persists for later redelivery.
        Returns the recovered runs (``run_id``/``platform``).
        """
        cls._assist_recovery_done = True
        recovered: list[dict[str, Any]] = []
        db = getattr(context, "db", None)
        if db is None:
            return recovered
        runs = None
        try:
            db.executescript(_ASSIST_RUNS_DDL)
            runs = _runs_table(db)
            if runs is not None:
                rows = [r for r in runs.all()
                        if r.get("state") not in _ASSIST_TERMINAL_STATES]
                rows.sort(key=lambda r: r.get("started") or 0)
            else:
                terminal = ", ".join(f"'{s}'"
                                     for s in sorted(_ASSIST_TERMINAL_STATES))
                rows = db.query(
                    "SELECT run_id, platform, chat_key, started"
                    " FROM trial_assist_runs WHERE state NOT IN"
                    f" ({terminal}) ORDER BY started")
        except Exception as exc:  # noqa: BLE001
            record_failure("flow.recover_interrupted_runs.query", exc)
            return recovered
        notifier = None
        for row in rows or []:
            rid = str(row.get("run_id") or "")
            platform = str(row.get("platform") or "?")
            note = (
                "⚠️ the assisted signup for "
                f"{platform} was interrupted by a bot restart — I don't "
                "know how far the signup got before the process died. "
                "Check the site directly, then rerun if needed:\n"
                f"  /trial assist {platform}"
            )
            try:
                if runs is not None:
                    runs.update(rid, {"state": "interrupted", "note": note,
                                      "updated_at": time.time()})
                else:
                    db.execute(
                        "UPDATE trial_assist_runs SET state='interrupted',"
                        " note=?, updated_at=? WHERE run_id=?",
                        (note, time.time(), rid),
                    )
            except Exception as exc:  # noqa: BLE001
                record_failure("flow.recover_interrupted_runs.interrupt_mark", exc)
                _log.debug("trial run interrupt-mark failed for %s", rid)
            recovered.append({"run_id": rid, "platform": platform})
            try:
                if notifier is None:
                    from ..notifier import Notifier

                    gw = gateway
                    if gw is None:
                        gw = getattr(context, "gateway", None)
                    notifier = Notifier(context, gateway=gw)
                from ..alert_templates import trial_notice_doc
                from ...social.chat.present import body_text

                _title = f"trial assist interrupted — {platform}"
                _doc = trial_notice_doc(_title, note)
                notifier.publish("trial", _title, body_text(_doc),
                                 force=True, doc=_doc,
                                 alert_hints={
                                     "actionable": True,
                                     "subject": f"trial assist {platform}"})
            except Exception:  # noqa: BLE001 - reporting must not crash
                _log.exception("trial interrupt report failed for %s", rid)
        return recovered

    def assist_status(self) -> str:
        """Status of background assist runs (``/trial status``).

        Reads the durable run table, so runs from before a restart show
        up too — interrupted ones say so honestly instead of vanishing.
        """
        with self._assist_lock:
            runs = list(self._assist_runs.items())
        watch_lines = self._sms_watch_status_lines()
        if not runs and not watch_lines:
            return "no assisted signups yet — /trial assist <platform> to start one."
        lines = []
        if runs:
            lines.append("assisted signups:")
            ordered = sorted(runs, key=lambda kv: kv[1].get("started", 0))
            if len(ordered) > 10:
                lines.append(f"  (showing latest 10 of {len(ordered)})")
                ordered = ordered[-10:]
            for run_id, run in ordered:
                when = time.strftime("%H:%M",
                                     time.localtime(run.get("started", 0)))
                state = run.get("state") or "?"
                marker = " ⚠️" if state == "interrupted" else ""
                lines.append(
                    f"  {run.get('platform')} [{state}]{marker} started {when}"
                )
                note = str(run.get("note") or "")
                if note:
                    lines.append(f"    {note[:220]}")
        lines.extend(watch_lines)
        lines.extend(self._signup_attempt_lines())
        return "\n".join(lines)

    def _signup_attempt_lines(self) -> list[str]:
        """Per-attempt signup records for ``/trial status``."""
        if self.db is None:
            return []
        try:
            from ...accounts.signup_driver import SignupAttemptStore
        except Exception as exc:  # noqa: BLE001
            record_failure("flow._signup_attempt_lines.import", exc)
            return []
        try:
            attempts = SignupAttemptStore(self.db).list(limit=10)
        except Exception as exc:  # noqa: BLE001
            record_failure("flow._signup_attempt_lines.list", exc)
            return []
        if not attempts:
            return []
        lines = ["signup attempts:"]
        for attempt in attempts:
            wall = (f" — wall: {attempt.wall_kind.value}"
                    if attempt.wall_kind.value != "none" else "")
            lines.append(
                f"  {attempt.service} [{attempt.stage.value}]{wall} "
                f"persona: {attempt.persona_name or attempt.persona_id}"
            )
            if attempt.note:
                lines.append(f"    {attempt.note[:200]}")
        return lines

    # ── durable sms-watch state ─────────────────────────────────────────
    #
    # A verification-code watch outlives the chat turn that started it;
    # the rows in ``trial_sms_watches`` outlive the process.  A restart
    # can never silently swallow a watch: anything still ``watching``
    # past its deadline is closed as ``timeout`` and reported once via
    # the durable notifier; anything still inside its deadline is
    # re-armed for the remaining time, because the pinned number info
    # is all a fresh poll thread needs.

    def _ensure_sms_watches_table(self) -> None:
        if self.db is None:
            return
        try:
            self.db.executescript(_SMS_WATCHES_DDL)
        except Exception as exc:  # noqa: BLE001 - table is best-effort
            record_failure("flow._ensure_sms_watches_table", exc)
            _log.debug("trial sms watches table unavailable")

    def _register_sms_watch(self, watch_id: str, info: dict[str, Any],
                            chat_key: str, started: float,
                            timeout: float) -> None:
        number = info.get("masked") or info.get("number") or "?"
        with self._sms_lock:
            self._sms_watches[watch_id] = {
                "number": str(number),
                "number_info": dict(info),
                "chat_key": str(chat_key or ""),
                "started": started,
                "deadline": started + timeout,
                "timeout": timeout,
                "state": "watching",
                "code": "",
                "note": "",
            }
        self._persist_sms_watch(watch_id)

    def _set_sms_watch_state(self, watch_id: str, state: str, *,
                             code: str = "", note: str = "") -> None:
        with self._sms_lock:
            watch = self._sms_watches.get(watch_id)
            if watch is None:
                return
            watch["state"] = state
            if code:
                watch["code"] = code
            if note:
                watch["note"] = note
        self._persist_sms_watch(watch_id)

    def _persist_sms_watch(self, watch_id: str) -> None:
        """Write one watch row. Never holds the lock while touching the DB."""
        if self.db is None:
            return
        with self._sms_lock:
            watch = dict(self._sms_watches.get(watch_id, {}))
        if not watch:
            return
        try:
            watches = _watches_table(self.db)
            if watches is not None:
                watches.put({
                    "watch_id": watch_id,
                    "number": str(watch.get("number", "")),
                    "number_info": json.dumps(watch.get("number_info")
                                              or {}),
                    "chat_key": str(watch.get("chat_key", "")),
                    "started": float(watch.get("started", 0) or 0),
                    "deadline": float(watch.get("deadline", 0) or 0),
                    "timeout": float(watch.get("timeout", 0) or 0),
                    "state": str(watch.get("state", "")),
                    "code": str(watch.get("code", "")),
                    "note": str(watch.get("note", ""))[:2000],
                    "updated_at": time.time()})
            else:
                self.db.execute(
                    "INSERT OR REPLACE INTO trial_sms_watches"
                    " (watch_id, number, number_info, chat_key, started,"
                    "  deadline, timeout, state, code, note, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (watch_id, str(watch.get("number", "")),
                     json.dumps(watch.get("number_info") or {}),
                     str(watch.get("chat_key", "")),
                     float(watch.get("started", 0) or 0),
                     float(watch.get("deadline", 0) or 0),
                     float(watch.get("timeout", 0) or 0),
                     str(watch.get("state", "")),
                     str(watch.get("code", "")),
                     str(watch.get("note", ""))[:2000], time.time()),
                )
        except Exception as exc:  # noqa: BLE001 - persistence is best-effort
            record_failure("flow._persist_sms_watch", exc)
            _log.debug("trial sms watch persist failed for %s", watch_id)

    def _load_sms_watches(self) -> None:
        """Reload persisted watches; prune terminal ones older than the TTL."""
        if self.db is None:
            return
        watches = _watches_table(self.db)
        try:
            if watches is not None:
                rows = watches.all()
                rows.sort(key=lambda r: r.get("started") or 0)
            else:
                rows = self.db.query(
                    "SELECT watch_id, number, number_info, chat_key, started,"
                    " deadline, timeout, state, code, note"
                    " FROM trial_sms_watches ORDER BY started")
        except Exception as exc:  # noqa: BLE001
            record_failure("flow._load_sms_watches.query", exc)
            return
        cutoff = time.time() - _SMS_WATCH_TTL
        terminal = ", ".join(f"'{s}'"
                             for s in sorted(_SMS_WATCH_TERMINAL_STATES))
        with self._sms_lock:
            for row in rows or []:
                wid = str(row.get("watch_id") or "")
                if not wid or wid in self._sms_watches:
                    continue
                try:
                    info = json.loads(row.get("number_info") or "{}")
                except Exception as exc:  # noqa: BLE001 - corrupt row, keep going
                    record_failure("flow._load_sms_watches.number_info", exc)
                    info = {}
                self._sms_watches[wid] = {
                    "number": str(row.get("number") or ""),
                    "number_info": info if isinstance(info, dict) else {},
                    "chat_key": str(row.get("chat_key") or ""),
                    "started": float(row.get("started") or 0),
                    "deadline": float(row.get("deadline") or 0),
                    "timeout": float(row.get("timeout") or 0),
                    "state": str(row.get("state") or ""),
                    "code": str(row.get("code") or ""),
                    "note": str(row.get("note") or ""),
                }
        try:
            if watches is not None:
                watches.delete_where({
                    "started": {"$lt": cutoff},
                    "state": {"$in": sorted(_SMS_WATCH_TERMINAL_STATES)}})
            else:
                self.db.execute(
                    "DELETE FROM trial_sms_watches WHERE started < ?"
                    f" AND state IN ({terminal})",
                    (cutoff,),
                )
        except Exception as exc:  # noqa: BLE001 - pruning is best-effort
            record_failure("flow._load_sms_watches.prune", exc)
            _log.debug("trial sms watch prune failed")

    def _maybe_recover_sms_watches(self) -> None:
        """One recovery pass per process, on first use after boot."""
        cls = type(self)
        if cls._sms_recovery_done:
            return
        cls._sms_recovery_done = True
        try:
            resumed = cls.recover_interrupted_watches(self.context,
                                                      self.gateway)
        except Exception:  # noqa: BLE001 - recovery must not break init
            _log.exception("trial sms watch recovery failed")
            return
        if resumed:
            # keep the in-memory view consistent with the rows the
            # recovery pass just re-armed or closed.
            with self._sms_lock:
                for item in resumed:
                    watch = self._sms_watches.get(item.get("watch_id", ""))
                    if watch is None:
                        continue
                    watch["state"] = item.get("state", watch.get("state"))
                    if item.get("note"):
                        watch["note"] = item["note"]

    @classmethod
    def recover_interrupted_watches(
        cls, context: Any, gateway: Any = None
    ) -> list[dict[str, Any]]:
        """Resume or close watches killed by a restart. Never raises.

        Called once per process (first TrialFlow use, plus the runtime
        startup hook).  Watches still inside their deadline are re-armed
        for the remaining time on a fresh daemon thread — the pinned
        number info is everything the poll needs.  Watches past their
        deadline are closed as ``timeout`` with an honest note.  Both
        paths report once through the durable notifier, so even with no
        live gateway the row persists for later redelivery.
        Returns the recovered watches (``watch_id``/``state``/``note``).
        """
        cls._sms_recovery_done = True
        recovered: list[dict[str, Any]] = []
        db = getattr(context, "db", None)
        if db is None:
            return recovered
        watches = None
        try:
            db.executescript(_SMS_WATCHES_DDL)
            watches = _watches_table(db)
            if watches is not None:
                rows = watches.find({"state": "watching"})
                rows.sort(key=lambda r: r.get("started") or 0)
            else:
                rows = db.query(
                    "SELECT watch_id, number, number_info, chat_key, started,"
                    " deadline, timeout FROM trial_sms_watches"
                    " WHERE state='watching' ORDER BY started")
        except Exception as exc:  # noqa: BLE001
            record_failure("flow.recover_interrupted_watches.query", exc)
            return recovered
        now = time.time()
        notifier = None
        # (number, note) per watch — reported as ONE message after the loop
        # so a restart with many live watches doesn't spam one ping each.
        resumed_items: list[tuple[str, str]] = []
        expired_items: list[tuple[str, str]] = []

        def _notifier() -> Any:
            nonlocal notifier
            if notifier is None:
                from ..notifier import Notifier

                gw = gateway
                if gw is None:
                    gw = getattr(context, "gateway", None)
                notifier = Notifier(context, gateway=gw)
            return notifier

        def _finish(watch_id: str, state: str, code: str,
                    note: str) -> None:
            try:
                if watches is not None:
                    watches.update(watch_id, {
                        "state": state, "code": code,
                        "note": note[:2000], "updated_at": time.time()})
                else:
                    db.execute(
                        "UPDATE trial_sms_watches SET state=?, code=?, "
                        "note=?, updated_at=? WHERE watch_id=?",
                        (state, code, note[:2000], time.time(), watch_id),
                    )
            except Exception as exc:  # noqa: BLE001
                record_failure("flow.recover_interrupted_watches.finish", exc)
                _log.debug("trial sms watch close failed for %s", watch_id)

        def _report_watch_recovery(
            resumed: list[tuple[str, str]],
            expired: list[tuple[str, str]],
            notify: Callable[[], Any],
        ) -> None:
            """Report the recovery pass in ONE owner message. Never raises.

            A single watch keeps the exact per-watch message it always had
            (same title/body, so nothing downstream changes).  Two or more
            collapse into a digest — one line per watch — so a restart with
            a busy watch table doesn't deliver N separate pings.
            """
            total = len(resumed) + len(expired)
            if total == 0:
                return
            if total == 1:
                if resumed:
                    number, note = resumed[0]
                    title = f"sms code watch resumed — {number}"
                else:
                    number, note = expired[0]
                    title = f"sms code watch expired — {number}"
            else:
                lines: list[str] = []
                if resumed:
                    lines.append(f"🔄 resumed ({len(resumed)}):")
                    lines.extend(
                        f"  • {number} — {note[:220]}"
                        for number, note in resumed
                    )
                if expired:
                    lines.append(f"⌛ expired ({len(expired)}):")
                    lines.extend(
                        f"  • {number} — {note[:220]}"
                        for number, note in expired
                    )
                title = (f"sms code watches recovered — "
                         f"{len(resumed)} resumed, {len(expired)} expired")
                note = "\n".join(lines)
            try:
                from ..alert_templates import trial_notice_doc
                from ...social.chat.present import body_text

                _doc = trial_notice_doc(title, note)
                notify().publish("trial", title, body_text(_doc),
                                 force=True, doc=_doc,
                                 alert_hints={
                                     "notice": True,
                                     "subject": "sms code watches"})
            except Exception:  # noqa: BLE001 - reporting never crashes
                _log.exception("sms watch recovery report failed")

        for row in rows or []:
            wid = str(row.get("watch_id") or "")
            number = str(row.get("number") or "?")
            chat_key = str(row.get("chat_key") or "")
            try:
                info = json.loads(row.get("number_info") or "{}")
            except Exception as exc:  # noqa: BLE001
                record_failure("flow.recover_interrupted_watches.number_info", exc)
                info = {}
            if not isinstance(info, dict):
                info = {}
            deadline = float(row.get("deadline") or 0)
            timeout = float(row.get("timeout") or 0)
            if deadline <= now:
                note = (
                    f"⌛ the sms code watch on {number} expired while the "
                    "bot was restarting — no code arrived in time. "
                    "The number may still work; start a fresh watch:\n"
                    "  /trial sms code"
                )
                _finish(wid, "timeout", "", note)
                recovered.append({"watch_id": wid, "state": "timeout",
                                  "note": note})
                expired_items.append((number, note))
                continue
            # still inside the deadline — re-arm for the remaining time.
            remaining = max(1.0, deadline - now)
            note = (
                f"🔄 resumed after a bot restart — still watching {number} "
                f"for another {remaining:.0f}s."
            )
            try:
                if watches is not None:
                    watches.update(wid, {"note": note[:2000],
                                         "updated_at": time.time()})
                else:
                    db.execute(
                        "UPDATE trial_sms_watches SET note=?, updated_at=?"
                        " WHERE watch_id=?",
                        (note[:2000], time.time(), wid),
                    )
            except Exception as exc:  # noqa: BLE001
                record_failure("flow.recover_interrupted_watches.resume_mark", exc)
                _log.debug("trial sms watch resume-mark failed: %s", wid)
            recovered.append({"watch_id": wid, "state": "watching",
                              "note": note})
            resumed_items.append((number, note))

            def _resumed(info: dict = dict(info), wid: str = wid,
                         number: str = number, chat_key: str = chat_key,
                         remaining: float = remaining,
                         note: str = note) -> None:
                from ...accounts.temp_sms import wait_code

                code = ""
                error = ""
                try:
                    code = wait_code(info, timeout=remaining)
                except Exception as exc:  # noqa: BLE001 - close honestly
                    error = str(exc)
                    _log.exception("resumed sms watch poll failed: %s",
                                   wid)
                finally:
                    try:
                        from ...storage.db import release_thread_connection

                        release_thread_connection(db)
                    except Exception:  # noqa: BLE001 - best-effort
                        pass
                if code:
                    result = f"📩 verification code: {code}"
                    _state, _code = "done", code
                elif error:
                    result = (f"⚠️ the resumed sms code watch on {number} "
                              f"errored: {error}. try again: /trial sms code")
                    _state, _code = "timeout", ""
                else:
                    result = (
                        f"no code arrived on {number} within "
                        f"{remaining:.0f}s of the resumed watch — the site "
                        "may not have sent one yet. try again: "
                        "/trial sms code"
                    )
                    _state, _code = "timeout", ""
                # Report BEFORE the state flip: the state is the
                # signal a reader uses for "the watch finished",
                # and the report must already exist by then.  The
                # old order (finish, then report) left a window
                # where the row said "done" while the code
                # notification was still in flight — a reader in
                # that window saw a finished watch with no code
                # reported.  _finish still runs even when the
                # report fails (the try below never raises), so
                # the row still records the outcome either way.
                try:
                    from ..alert_templates import trial_notice_doc
                    from ...social.chat.present import body_text

                    _title = f"sms code watch — {number}"
                    _doc = trial_notice_doc(_title, result)
                    _notifier().publish(
                        "trial", _title, body_text(_doc), force=True,
                        doc=_doc,
                        alert_hints=(
                            {"actionable": True,
                             "subject": f"sms watch {number}"} if code else
                            {"failed": True,
                             "subject": f"sms watch {number}"} if error else
                            {"notice": True,
                             "subject": f"sms watch {number}"}))
                except Exception:  # noqa: BLE001 - reporting never crashes
                    _log.exception("resumed sms watch report failed: %s",
                                   wid)
                _finish(wid, _state, _code, result)

            thread = threading.Thread(target=_resumed,
                                      name="trial-sms-watch-resumed",
                                      daemon=True)
            thread.start()
        # one owner message for the whole recovery pass — digest when
        # several watches were live, the same single message as before
        # when only one was.
        _report_watch_recovery(resumed_items, expired_items, _notifier)
        return recovered

    def _sms_watch_status_lines(self) -> list[str]:
        """Watch section for ``/trial status`` — reads the durable table."""
        with self._sms_lock:
            watches = list(self._sms_watches.items())
        if not watches:
            return []
        lines = ["sms code watches:"]
        ordered = sorted(watches, key=lambda kv: kv[1].get("started", 0))
        if len(ordered) > 10:
            lines.append(f"  (showing latest 10 of {len(ordered)})")
            ordered = ordered[-10:]
        for _watch_id, watch in ordered:
            when = time.strftime("%H:%M",
                                 time.localtime(watch.get("started", 0)))
            state = watch.get("state") or "?"
            lines.append(f"  {watch.get('number')} [{state}] started {when}")
            note = str(watch.get("note") or "")
            if note:
                lines.append(f"    {note[:220]}")
            elif watch.get("code"):
                lines.append(f"    code: {watch.get('code')}")
        return lines

    def _audit(self, action: str, platform: str = "",
               outcome: str = "") -> None:
        """Append one secret-free row to the trial action audit log.

        Never carries credentials, codes, or secrets — action/platform/
        outcome only.  The log lives next to the trial vault data so a
        later review can answer "what did the trial flow touch, when".
        """
        try:
            home = self.vault.home
            home.mkdir(parents=True, exist_ok=True)
            row = {
                "ts": time.time(),
                "action": action,
                "platform": (platform or "").lower(),
                "outcome": (outcome or "")[:200],
            }
            with open(home / _TRIAL_AUDIT_LOG, "a",
                       encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
        except Exception as exc:  # noqa: BLE001 - audit never breaks the action
            record_failure("flow._audit", exc)
            _log.debug("trial action audit write failed")

    def _notify_owner(self, title: str, body: str, chat_key: str = "",
                      alert_hints: Any = None) -> None:
        """Deliver a background-run report to the owner. Never raises.

        ``alert_hints`` (Pass 7 completion, F7) is supplied by call
        sites that KNOW the outcome (assist finish, sms watch close);
        the signup driver's own callback carries no outcome field, so
        its reports stay un-tiered rather than classified by guessing
        at the title text."""
        try:
            from ..notifier import Notifier
            from ..alert_templates import trial_notice_doc
            from ...social.chat.present import body_text

            gateway = self.gateway
            if gateway is None:
                gateway = getattr(self.context, "gateway", None)
            notifier = Notifier(self.context, gateway=gateway)
            # Formatting F5: the notice publishes as a presentation
            # Doc under the exact historical kind + title.
            doc = trial_notice_doc(title, body)
            notifier.publish("trial", title, body_text(doc), force=True,
                             doc=doc, alert_hints=alert_hints)
        except Exception:  # noqa: BLE001 - reporting must not crash the run
            _log.exception("trial owner notification failed")

    # ── temp SMS numbers (verification codes) ────────────────────────────

    def temp_number(self, country: str = "us",
                    provider: str = "simcodes") -> str:
        """Grab a free temp number for SMS verification (``/trial sms``).

        Tries providers in cascade order (then fallback countries), so
        one provider outage doesn't hard-fail the grab — the ``provider``
        argument just picks which provider is tried first.  The number
        is stashed in kv_store so ``/trial sms code`` can poll it without
        the owner pasting JSON around.  Free providers, no API key — the
        number is public, so it is only good for throwaway verification
        codes, never for anything sensitive.
        """
        from ...accounts.temp_sms import (
            CASCADE_PROVIDERS,
            grab_number_cascade,
        )

        preferred = (provider or "simcodes").strip() or "simcodes"
        providers = tuple([preferred]
                          + [p for p in CASCADE_PROVIDERS if p != preferred])
        info = grab_number_cascade(
            country=(country or "us").strip() or "us",
            providers=providers,
        )
        if info.get("status") != "ok":
            return f"❌ {info.get('notes', 'could not grab a number')}"
        self._stash_temp_number(info)
        self._audit("temp_number", "", info.get("provider", ""))
        return (
            "📱 temp number (free, public inbox — verification codes only):\n"
            f"  number: {info['number']}\n"
            f"  country: {info.get('country_name') or info.get('country')}\n"
            f"  provider: {info['provider']}\n"
            "hand it to the signup form, then:\n"
            "  /trial sms code"
        )

    def temp_sms_code(self, *, sender_hint: str = "",
                      timeout: float = 120) -> str:
        """Poll the stashed temp number for a verification code.

        Blocks up to ``timeout`` seconds polling the public inbox, then
        returns the code or a timeout note.  Blocking by nature — chat
        handlers should prefer :meth:`temp_sms_code_async`.
        """
        info = self._load_temp_number()
        if not info:
            return "no temp number stashed — grab one first: /trial sms [country]"
        from ...accounts.temp_sms import wait_code

        code = wait_code(info, sender_hint=sender_hint, timeout=timeout)
        return _format_sms_poll_result(info, code, timeout)

    def temp_sms_code_async(self, chat_key: str = "",
                            timeout: float = 180) -> str:
        """Watch the stashed temp number in the background (``/trial sms code``).

        Returns immediately; the code (or a timeout note) is reported to
        the owner's chat when it lands.  The chat thread never blocks.

        The watch is durable: its row in ``trial_sms_watches`` pins the
        exact temp number grabbed (a newer ``/trial sms`` can't hijack
        it) and a restart resumes live watches or closes expired ones
        instead of silently dropping them.
        """
        info = self._load_temp_number()
        if not info:
            return "no temp number stashed — grab one first: /trial sms [country]"
        number = info.get("masked") or info.get("number") or "?"
        watch_id = new_id()
        started_at = time.time()  # epoch: persisted watch deadline
        self._register_sms_watch(watch_id, info, chat_key, started_at, timeout)

        thread = threading.Thread(
            target=self._run_sms_watch,
            args=(watch_id, dict(info), chat_key, str(number), timeout),
            name="trial-sms-watch",
            daemon=True,
        )
        thread.start()
        self._audit("sms_watch_start", "", str(number))
        return (
            f"👀 watching {number} for a verification code "
            f"(up to {timeout:.0f}s) — I'll ping you here the moment one lands."
        )

    def _run_sms_watch(self, watch_id: str, info: dict[str, Any],
                       chat_key: str, number: str, timeout: float) -> None:
        """Background poll for one watch. Pins ``info`` — never re-reads
        the kv_store, so a newer grabbed number can't hijack the watch."""
        from ...accounts.temp_sms import wait_code

        code = ""
        try:
            code = wait_code(info, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - the watch must close honestly
            _log.exception("sms watch poll failed for %s", watch_id)
            result = (f"⚠️ the sms code watch on {number} errored: {exc}. "
                      "try again: /trial sms code")
            self._set_sms_watch_state(watch_id, "timeout", note=result)
            self._audit("sms_watch", "", "error")
            self._notify_owner(f"sms code watch — {number}", result,
                               chat_key,
                               alert_hints={
                                   "failed": True,
                                   "subject": f"sms watch {number}"})
            return
        finally:
            try:
                from ...storage.db import release_thread_connection

                release_thread_connection(self.db)
            except Exception:  # noqa: BLE001 - cleanup is best-effort
                pass
        result = _format_sms_poll_result(info, code, timeout)
        self._set_sms_watch_state(
            watch_id, "done" if code else "timeout",
            code=code or "", note=result)
        self._audit("sms_watch", "",
                    "code received" if code else "timeout, no code")
        self._notify_owner(f"sms code watch — {number}", result,
                           chat_key,
                           alert_hints=(
                               {"actionable": True,
                                "subject": f"sms watch {number}"}
                               if code else
                               {"notice": True,
                                "subject": f"sms watch {number}"}))

    def _stash_temp_number(self, info: dict[str, Any]) -> None:
        if self.db is None:
            return
        try:
            KVStore(self.db).set(TEMP_SMS_KV_KEY, info)
        except Exception as exc:  # noqa: BLE001 - stash is best-effort
            record_failure("flow._stash_temp_number", exc)
            _log.debug("temp number stash failed")

    def _load_temp_number(self) -> dict[str, Any]:
        if self.db is None:
            return {}
        try:
            data = KVStore(self.db).get(TEMP_SMS_KV_KEY)
            return data if isinstance(data, dict) else {}
        except Exception as exc:  # noqa: BLE001
            record_failure("flow._load_temp_number", exc)
        return {}

    # ── disposable email inbox ───────────────────────────────────────────

    def disposable_inbox(self, service: str, limit: int = 10) -> str:
        """Poll the inbox of a stored disposable-email credential.

        ``service`` is the disposable provider name used at creation
        (``email_mailtm``, ``email_1secmail``, ``email_guerrilla``, ...).
        Needs the vault passphrase — the credential lives in the vault.
        """
        service = (service or "").strip().lower()
        if not service:
            raise ToolError("usage: /trial inbox <service>")
        username, msgs, error = self.disposable_inbox_messages(
            service, limit=limit)
        if error:
            return error
        if not msgs:
            return f"inbox for {username} is empty — no messages yet."
        lines = [f"📧 inbox: {username}"]
        for m in msgs[:limit]:
            frm = str(m.get("from", ""))[:60]
            subj = str(m.get("subject", ""))[:80]
            date = str(m.get("date", ""))[:24]
            lines.append(f"  • {subj or '(no subject)'} — {frm} [{date}]")
        return "\n".join(lines)

    def disposable_inbox_messages(
        self, service: str, limit: int = 10
    ) -> tuple[str, list[dict[str, Any]], str]:
        """Raw disposable-inbox poll: (address, messages, error).

        ``error`` is "" on success.  Used by the CLI's ``--json`` path.
        """
        service = (service or "").strip().lower()
        if not service:
            return "", [], "usage: /trial inbox <service>"
        try:
            from ...accounts.creator import AccountCreator
            from ...accounts.vault import VaultLockedError

            try:
                vault = self._personal_vault()
            except VaultLockedError as exc:
                return "", [], str(exc)
            creator = AccountCreator(vault, db=self.db,
                                 owner_options=self.owner_options)
            creds = vault.list_all(service=service, active_only=True)
            targets = [c for c in creds
                       if (c.credential_type or "") == "disposable_email"]
            if not targets:
                names = sorted({c.service for c in creds})
                hint = (f" (vault has for {service!r}: {', '.join(names)})"
                        if names else "")
                return "", [], (f"no disposable-email credential stored for "
                                 f"{service!r}{hint}")
            cred = targets[0]
            msgs = creator.check_disposable_inbox(cred, limit=limit)
            return cred.username, list(msgs or []), ""
        except Exception as exc:  # noqa: BLE001
            return "", [], f"inbox check failed: {exc}"

    def _owner_identity(self) -> dict[str, str]:
        """Read the owner's identity bank (set via /identity)."""
        try:
            from ...accounts.creator import AccountCreator
            # AccountCreator persists identity to kv_store; read it directly
            # without needing a full creator instance.
            db = self.db
            if db is None:
                return {}
            data = KVStore(db).get(AccountCreator.IDENTITY_KV_KEY)
            if not data:
                return {}
            return data
        except Exception as exc:  # noqa: BLE001
            record_failure("flow._owner_identity", exc)
            return {}

    def _generate_disposable_identity(
        self, platform: str, persona_id: str = "", *,
        fresh: bool = False, name: str | None = None,
        name_shape: str | None = None,
    ) -> tuple[Any, dict[str, str]]:
        """Mint (or re-fetch) the persona for a trial signup.

        The single construction path for persona identities, used by
        :meth:`assist` and :meth:`confirm_signup`. The identity is
        minted through the sealed :class:`TrialIdentityBinder` and
        bridged into an :class:`IdentityBank` Persona (the shape the
        signup driver reads) via ``Persona.from_trial_identity`` +
        ``IdentityBank.adopt``. Default reuse is exactly-once for one
        flow's retries; ``fresh=True`` binds an additional distinct
        identity (second account). ``name``/``name_shape`` choose the
        name shape (verbatim owner name, realistic, disposable-
        labelled). Returns ``(persona, identity_dict)`` — the dict
        carries name, email slot, persona_id and the disposable
        LABEL, never the secret.
        """
        from ...accounts.identity_bank import Persona

        bank = self._identity_bank()
        if persona_id:
            persona = bank.get(persona_id)
            if persona is not None:
                return persona, {
                    "name": persona.name,
                    "email": persona.email
                            or "(temp address minted at signup)",
                    "disposable": str(persona.disposable).lower(),
                    "platform": platform,
                    "persona_id": persona.id,
                }
        binder = TrialIdentityBinder(self._trial_home)
        kwargs: dict[str, Any] = {}
        if name:
            kwargs["name"] = name
        if name_shape:
            kwargs["name_shape"] = name_shape
        identity = binder.bind(platform, fresh=fresh, **kwargs)
        persona = Persona.from_trial_identity(identity)
        bank.adopt(persona)
        return persona, {
            "name": persona.name,
            "email": persona.email or "(temp address minted at signup)",
            "disposable": str(persona.disposable).lower(),
            "platform": platform,
            "persona_id": persona.id,
        }

    def _identity_bank(self):
        """Vault-side identity bank (vault when an owner credential
        opens the personal vault; table backend otherwise)."""
        from ...accounts.identity_bank import IdentityBank

        vault = None
        if self.db is not None:
            try:
                vault = self._personal_vault()
            except Exception as exc:  # noqa: BLE001 - fall back to table backend
                record_failure("flow._identity_bank", exc)
                vault = None
        return IdentityBank(db=self.db, vault=vault)

    def _confirmation_gate(self):
        """Process-local confirmation gate for persona use.

        Process-local by design: a restart drops pending confirmations
        and ``/trial confirm`` then honestly reports an unknown token
        (the owner reruns ``/trial assist`` for a fresh card).
        """
        global _CONFIRM_GATE
        if _CONFIRM_GATE is None:
            from ...accounts.identity_bank import ConfirmationGate

            _CONFIRM_GATE = ConfirmationGate(
                standing_authorization=(
                    self.owner_options.auto_confirm_personas))
        else:
            # The owner's standing authorization is current config,
            # not whatever the first flow in this process resolved.
            _CONFIRM_GATE.set_standing_authorization(
                self.owner_options.auto_confirm_personas)
        return _CONFIRM_GATE

    def _owner_contacts(self) -> dict[str, list[str]]:
        """The owner's real contact details — the signup driver checks
        every contact it touches against these and fails closed."""
        identity = self._owner_identity()
        emails = [identity.get("email", "")] if identity.get("email") else []
        phones = [identity.get("phone", "")] if identity.get("phone") else []
        return {"emails": [e for e in emails if e],
                "phones": [p for p in phones if p]}

    @staticmethod
    def _trial_page_factory():
        """Open a real rendered browser tab for form driving.

        Raises when no browser/playwright is available — the driver
        treats that as "no page" and hands to the owner honestly.
        """
        from ...browser.service import BrowserService

        svc = BrowserService()
        return svc.open_rendered_tab("trial-signup")

    @staticmethod
    def run_browser_task(steps: list[dict[str, Any]],
                         session: str = "trial-signup") -> dict[str, Any]:
        """Run a declarative browser task program for a signup scenario.

        ``steps`` is a list of ``{act, ...}`` — open/fill/click/submit/
        wait/screenshot/extract/observe/scroll/press — executed on a real
        Chromium tab via the spine ``browser`` tool's rendered engine.
        Lets signup scenarios be expressed as data (brain-generatable)
        instead of hardcoded Python. Raises honestly when Playwright is
        missing.
        """
        from ...tools.browser import get_rendered_session
        sess = get_rendered_session(session)
        try:
            return sess.task(steps=steps)
        finally:
            try:
                sess.close()
            except Exception:  # noqa: BLE001 - close is best-effort
                pass

    # ── save + deliver ───────────────────────────────────────────────────────
    def save(self, platform: str, login: str, secret: str, note: str = "") -> dict:
        if not (platform and login and secret):
            raise ToolError("usage: /trial save <platform> <login> <password>")
        stored = self.vault.store(platform, login, secret, note)
        overwrote = bool(stored.get("overwrote"))
        # The saved account consumes any identity draft bound for it:
        # the next assist mints/binds fresh instead of reusing the
        # completed account's identity. Other accounts are untouched.
        try:
            TrialIdentityBinder(self._trial_home).clear(platform)
        except Exception as exc:  # noqa: BLE001 - best-effort
            record_failure("flow.save.clear_binder", exc)
        self._audit("save", platform,
                    "overwrote existing" if overwrote else "stored")
        return {"platform": platform.lower(), "login": login,
                "overwrote": overwrote,
                "count": int(stored.get("count") or 1),
                "logins": list(stored.get("logins") or [login])}

    def deliver(self, platform: str, gateway: Any = None, via: str = "",
                login: str = "") -> str:
        """Send a stored credential pair to the owner on live channels.

        ``via`` is the chat the command came from (e.g. ``telegram:123``) —
        used as a fallback destination per platform. With several
        accounts stored for the platform, ``login=`` picks one;
        omitted, the most recently stored account is delivered and the
        other logins are named (never their secrets).
        """
        entry = self.vault.get(platform, login=login)
        if entry is None:
            if TrialIdentityBinder(self._trial_home).has(
                    platform.strip().lower()):
                raise ToolError(
                    f"no completed trial account for {platform!r} yet — "
                    "the identity is drafted but the signup is not "
                    f"finished. Run /trial assist {platform} to drive it.")
            raise ToolError(f"no stored trial account for {platform!r} (try /trial list)")
        if entry.get("unreadable"):
            raise ToolError(f"{platform}: stored credential is unreadable (key/tamper)")
        if is_binder_draft(entry, platform):
            raise ToolError(
                f"no completed trial account for {platform!r} yet — the "
                "identity is drafted but the signup is not finished. "
                f"Run /trial assist {platform} to drive it.")
        secret = entry["secret"]
        others = [
            str(r.get("login") or "?")
            for r in self.vault.list()
            if r.get("platform") == entry["platform"]
            and str(r.get("login") or "").lower()
            != str(entry["login"]).lower()
            and not is_binder_draft(r, entry["platform"])
        ]
        body = (
            f"trial account — {entry['platform']}\n"
            f"login: {entry['login']}\n"
            f"password: {secret}"
            + (f"\nnote: {entry['note']}" if entry.get("note") else "")
            + (f"\nalso stored for {entry['platform']}: "
               + ", ".join(others) if others else "")
        )
        targets = self._delivery_targets(gateway, via)
        sent = []
        for plat, key in targets:
            ok = self._send(plat, key, body, gateway)
            if ok:
                sent.append(plat)
        if not sent:
            # No live channel (or dry run): hand the text back so the caller
            # can show it — the credential still exists, just undelivered.
            self._audit("deliver", platform, "no live channel — shown inline")
            return "(no live WhatsApp/Telegram in this session — shown here)\n" + body
        self._audit("deliver", platform, "sent on " + ",".join(sent))
        return "sent on: " + ", ".join(sent)

    def _delivery_targets(self, gateway: Any, via: str) -> list[tuple[str, str]]:
        """(platform, chat_key) pairs to try, deduped, in delivery order."""
        targets: list[tuple[str, str]] = []
        for plat in active_delivery_platforms(gateway):
            key = self._owner_chat_key(plat) or self._fallback_key(plat, via)
            if key:
                targets.append((plat, key))
        # If the command came from a delivery platform, make sure it's covered
        # even if the gateway report is stale.
        if via and ":" in via:
            plat, _, cid = via.partition(":")
            if plat in _DELIVERY_ORDER and not any(t[0] == plat for t in targets):
                targets.append((plat, f"{plat}:{cid}"))
        return targets

    def _owner_chat_key(self, platform: str) -> str:
        partner = getattr(self.settings, "partner", None) if self.settings else None
        raw = getattr(partner, "owner_chats", "") or ""
        for key in raw.split(","):
            key = key.strip()
            if key.startswith(f"{platform}:"):
                return key
        return ""

    def _fallback_key(self, platform: str, via: str) -> str:
        if via and via.startswith(f"{platform}:"):
            return via
        return ""

    def _send(self, platform: str, chat_key: str, text: str, gateway: Any = None) -> bool:
        if self._sender is not None:
            result = self._sender(platform, chat_key, text)
            return bool(getattr(result, "ok", result))
        if gateway is None:
            gateway = getattr(self.context, "gateway", None)
        if gateway is None:
            return False
        from ...social.chat.base import ChatRef

        plat, _, cid = chat_key.partition(":")
        try:
            result = gateway.send(plat, ChatRef(platform=plat, chat_id=cid), text)
            return bool(getattr(result, "ok", False))
        except Exception as exc:  # noqa: BLE001 - delivery is best-effort
            record_failure("flow._send", exc)
            return False

    # ── listing / removal ────────────────────────────────────────────────────
    def list(self) -> str:
        rows = self.vault.list()
        if not rows:
            return "no stored trial accounts yet."
        lines = ["stored trial accounts:"]
        for row in rows:
            when = time.strftime("%Y-%m-%d", time.localtime(row.get("saved_at", 0)))
            stale = ("  ⚠️ saved over 90 days ago — consider rotating"
                     if row.get("stale") else "")
            platform = str(row.get("platform") or "")
            if platform.endswith("#identities"):
                base = platform[: -len("#identities")]
                lines.append(
                    f"  {base}: identity drafted — signup not "
                    f"complete (bound {when})")
            elif is_binder_draft(row, platform):
                lines.append(
                    f"  {platform}: identity drafted — signup not "
                    f"complete (bound {when})")
            else:
                lines.append(f"  {platform}: {row['login']}  (saved {when}){stale}")
        return "\n".join(lines)

    def remove(self, platform: str, login: str = "") -> str:
        """Delete one stored account (``login=``) or every account for
        the platform (omitted). Removing a single account leaves the
        others — and any bound identity drafts — untouched; retiring
        the whole platform also retires its drafts."""
        entry = self.vault.get(platform, login=login)
        was_draft = is_binder_draft(entry, platform)
        deleted = self.vault.delete(platform, login=login)
        binder_cleared = False
        if not login:
            try:
                binder_cleared = TrialIdentityBinder(
                    self._trial_home).clear(platform)
            except Exception as exc:  # noqa: BLE001 - best-effort
                record_failure("flow.remove.clear_binder", exc)
        if deleted or binder_cleared:
            self._audit("delete", platform, "deleted")
            if was_draft or (binder_cleared and not deleted):
                return (f"deleted trial identity draft for "
                        f"{platform.lower()} — a fresh identity will be "
                        "minted on the next assist.")
            if login:
                return (f"deleted trial account {login} for "
                        f"{platform.lower()}.")
            return f"deleted trial account for {platform.lower()}."
        self._audit("delete", platform, "not found")
        return f"no stored trial account for {platform.lower()}."

    def audit_log(self, platform: str = "", limit: int = 20) -> str:
        """Recent secret-free trial action audit rows (``/trial audit``).

        Answers "what did the trial flow touch, when" — actions and
        platforms only, never secrets or codes.
        """
        home = self.vault.home
        path = home / _TRIAL_AUDIT_LOG
        if not path.exists():
            return "no trial audit rows yet."
        rows: list[dict[str, Any]] = []
        try:
            for line in path.read_text("utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception as exc:  # noqa: BLE001 - skip corrupt lines
                    record_failure("flow.audit_log.line", exc)
                    continue
                if isinstance(row, dict) and (
                        not platform
                        or str(row.get("platform") or "") == platform.lower()):
                    rows.append(row)
        except Exception as exc:  # noqa: BLE001 - best-effort read
            record_failure("flow.audit_log.read", exc)
            return "could not read the trial audit log."
        rows.sort(key=lambda r: r.get("ts", 0), reverse=True)
        rows = rows[:max(1, limit)]
        if not rows:
            return "no trial audit rows yet."
        lines = ["trial audit (newest first):"]
        for row in rows:
            when = time.strftime("%m-%d %H:%M",
                                 time.localtime(row.get("ts", 0)))
            plat = row.get("platform") or "—"
            outcome = row.get("outcome") or ""
            lines.append(f"  {when}  {row.get('action')}  {plat}"
                         + (f"  ({outcome})" if outcome else ""))
        lines.extend(self._vault_audit_lines(platform, limit))
        return "\n".join(lines)

    def _vault_audit_lines(self, platform: str, limit: int) -> list[str]:
        """Vault-level access rows (store/get/delete/list) for the audit."""
        try:
            rows = self.vault.audit_trail(platform, limit=limit)
        except Exception as exc:  # noqa: BLE001 - best-effort
            record_failure("flow._vault_audit_lines", exc)
            return []
        if not rows:
            return []
        lines = ["vault access (newest first):"]
        for row in rows:
            when = time.strftime("%m-%d %H:%M",
                                 time.localtime(row.get("ts", 0)))
            plat = row.get("platform") or "—"
            ok = "" if row.get("ok", True) else "  (not found/unreadable)"
            lines.append(f"  {when}  {row.get('action')}  {plat}{ok}")
        return lines

    def _search_engine(self) -> Any:
        from ..search.engine import SearchEngine

        return SearchEngine(self.context)


def new_id() -> str:
    return new_short_id(length=12)
