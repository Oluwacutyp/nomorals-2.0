"""Account-provisioning spine tools — temp email + temp SMS, plus the
vault / creator / manager brain tool.

Plain-language access to the keyless verification helpers in
``nomorals.accounts``: grab a temp email or phone number, wait for the
verification code. Used by signup flows and directly by the owner.

Slice 5 (census #4): the vault, the account creator and the account
manager had a full CLI (``nm account ...``) but no brain tool — Devon
could mint temp inboxes but could not answer "which accounts do I
have", check their health, or create one. The ``accounts`` tool
below is that handle, over the same classes the CLI drives. It
never returns a secret: listings carry service/username/type only,
rotations report the new length, never the password — and passwords
are never accepted through the tool at all (``nm account
store-login`` keeps the hidden prompt).
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from ..core.limits import register_cap

ACCOUNTS_ACTIONS = ("status", "list", "health", "default", "create",
                    "pending", "resume", "cancel", "rotate", "profiles",
                    "profile", "deactivate", "delete", "identity",
                    "department")


# Registration only (slice 33): _env_cap() already reads this knob
# at call time; 0 (the default) = list every account.
register_cap("NM_ACCOUNTS_MAX_LIST", 0, area="accounts",
             what="most accounts shown by the accounts list action (0 = unlimited)")


def _env_cap(name: str) -> int:
    """Positive env cap, else 0 = unlimited (the default)."""
    try:
        return max(0, int(os.environ.get(name, "0") or 0))
    except ValueError:
        return 0


def _vault(context: Any) -> Any:
    """Open the vault with whatever owner credential is at hand.

    Raises VaultLockedError naming every source checked — the caller
    turns that into an honest ``ok: False`` (or a locked status).
    """
    from ..accounts.vault import open_vault

    db = getattr(context, "db", None) if context is not None else None
    if db is None:
        raise ValueError("accounts tool needs a context with a database")
    return open_vault(db, context=context, actor="accounts-tool")


def _manager(vault: Any) -> Any:
    from ..accounts.manager import AccountManager

    return AccountManager(vault)


def _creator(vault: Any, context: Any) -> Any:
    from ..accounts.creator import AccountCreator
    from .captcha import creator_solver_adapter

    settings = getattr(context, "settings", None) if context else None
    return AccountCreator(
        vault, db=getattr(context, "db", None),
        captcha_solver=creator_solver_adapter(
            solver_enabled=None, settings=settings),
        solver_enabled=None)


def _account_row(info: Any) -> dict[str, Any]:
    """AccountInfo → dict. No secret ever lives on this shape."""
    return {"service": info.service, "username": info.username,
            "credential_type": info.credential_type,
            "is_active": info.is_active,
            "is_expired": info.is_expired,
            "last_used": info.last_used,
            "use_count": info.use_count,
            "tags": list(info.tags or [])}


def _confirm(params: dict, action: str) -> dict[str, Any] | None:
    """Mutating actions need an explicit confirm=true in the call."""
    if params.get("confirm") is True:
        return None
    return {"ok": False,
            "error": f"accounts {action} is a mutating action — pass "
                     "confirm=true to run it"}


def accounts_tool(action: str = "status",
                  params: dict | None = None,
                  context: Any = None,
                  **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    params: service, username, tag, email, name, phone, id
    (checkpoint), note, length (rotate), clear (default), probe
    (health: run the server-side probe sweep), confirm (mutating
    actions), active_only (list).
    """
    from ..accounts.vault import VaultLockedError

    p = dict(params or {})
    p.update({k: v for k, v in kw.items() if v not in (None, "")})
    action = (action or "status").strip().lower()
    if action in ("store", "login"):
        return {"ok": False,
                "error": "passwords and logins never go through the "
                         f"brain tool — use `nm account {action}` "
                         "(store-login takes the password through a "
                         "hidden prompt; login drives the browser)"}
    if action not in ACCOUNTS_ACTIONS:
        raise ValueError(f"unknown accounts action {action!r}; "
                         f"use one of {', '.join(ACCOUNTS_ACTIONS)}")
    if action == "department":
        # Department corporation surface (wave 10). No vault needed:
        # health/QA/metrics/learning/proofs are machinery-only and
        # never touch a secret. params.action selects the sub-action.
        from ..accounts.department import run_accounts_department
        sub = str(p.get("sub_action") or p.get("department_action")
                  or "health")
        return run_accounts_department(sub)
    if action == "status":
        try:
            vault = _vault(context)
        except VaultLockedError as exc:
            return {"ok": True, "unlocked": False,
                    "locked_reason": str(exc)}
        manager = _manager(vault)
        creator = _creator(vault, context)
        return {"ok": True, "unlocked": True,
                "stats": manager.get_stats(),
                "profiles": [prof.name
                             for prof in vault.list_profiles()],
                "pending_checkpoints": len(
                    creator.get_pending_checkpoints())}
    # Everything below needs the vault open.
    try:
        vault = _vault(context)
    except VaultLockedError as exc:
        return {"ok": False, "error": str(exc)}
    manager = _manager(vault)
    if action == "list":
        cap = _env_cap("NM_ACCOUNTS_MAX_LIST")
        rows = [_account_row(i) for i in manager.list_accounts(
            service=p.get("service") or None,
            tag=p.get("tag") or None,
            active_only=bool(p.get("active_only", True)))]
        truncated = bool(cap and len(rows) > cap)
        if truncated:
            rows = rows[:cap]
        return {"ok": True, "accounts": rows, "count": len(rows),
                "truncated": truncated,
                "note": ("list truncated by NM_ACCOUNTS_MAX_LIST "
                         "(0 = all)") if truncated else ""}
    if action == "health":
        if p.get("probe"):
            from ..accounts import SessionManager, check_all_health

            return {"ok": True, **check_all_health(
                manager, SessionManager(vault))}
        return {"ok": True, "issues": manager.health_check(),
                "probe": False,
                "note": "local checks only (expiry, reuse, unused) — "
                        "pass probe=true for the server-side sweep"}
    if action == "default":
        service = str(p.get("service") or "").strip()
        if not service:
            return {"ok": False,
                    "error": "default needs params.service"}
        if p.get("clear"):
            return {"ok": True, "service": service,
                    "cleared": manager.clear_default(service)}
        username = str(p.get("username") or "").strip()
        if not username:
            return {"ok": True, "service": service,
                    "default": manager.get_default(service)}
        manager.set_default(service, username)
        return {"ok": True, "service": service, "default": username}
    if action == "profiles":
        return {"ok": True, "profiles": [
            {"name": prof.name, "description": prof.description,
             "credentials": [{"service": c.service,
                              "username": c.username}
                             for c in prof.credentials]}
            for prof in vault.list_profiles()]}
    if action == "profile":
        name = str(p.get("name") or p.get("profile") or "").strip()
        if not name:
            return {"ok": False, "error": "profile needs params.name"}
        prof = vault.get_profile(name)
        return {"ok": True, "name": prof.name,
                "description": prof.description,
                "credentials": [{"service": c.service,
                                 "username": c.username}
                                for c in prof.credentials]}
    if action == "identity":
        creator = _creator(vault, context)
        name = str(p.get("name") or "").strip()
        email = str(p.get("email") or "").strip()
        if name or email:
            if not (name and email):
                return {"ok": False,
                        "error": "identity set needs both name and email"}
            creator.set_owner_identity(
                name, email, phone=str(p.get("phone") or "") or None)
            return {"ok": True, "identity": {"name": name,
                                             "email": email}}
        return {"ok": True,
                "identity": creator.get_owner_identity()}
    if action == "pending":
        creator = _creator(vault, context)
        service = str(p.get("service") or "").strip() or None
        return {"ok": True, "pending": [
            c.to_dict() for c in
            creator.get_pending_checkpoints(service)]}
    if action == "resume":
        refused = _confirm(p, "resume")
        if refused:
            return refused
        creator = _creator(vault, context)
        checkpoint_id = str(p.get("id") or "").strip()
        if not checkpoint_id:
            return {"ok": False, "error": "resume needs params.id"}
        from ..accounts.creator import CreatedAccount

        result = creator.resume_checkpoint(
            checkpoint_id, note=str(p.get("note") or ""),
            owner_name=str(p.get("name") or "") or None,
            owner_email=str(p.get("email") or "") or None)
        if isinstance(result, CreatedAccount):
            return {"ok": True, "status": result.status,
                    "service": result.service,
                    "username": result.username,
                    "email": result.email}
        return {"ok": True, "status": "resolved",
                "checkpoint_id": result.id}
    if action == "cancel":
        refused = _confirm(p, "cancel")
        if refused:
            return refused
        creator = _creator(vault, context)
        checkpoint_id = str(p.get("id") or "").strip()
        if not checkpoint_id:
            return {"ok": False, "error": "cancel needs params.id"}
        cp = creator.cancel_checkpoint(checkpoint_id,
                                       note=str(p.get("note") or ""))
        return {"ok": True, "status": "cancelled",
                "checkpoint_id": cp.id}
    if action == "create":
        refused = _confirm(p, "create")
        if refused:
            return refused
        from ..accounts.creator import (
            AccountCheckpointPending,
            AccountExistsError,
        )

        service = str(p.get("service") or "").strip()
        if not service:
            return {"ok": False, "error": "create needs params.service"}
        creator = _creator(vault, context)
        try:
            account = asyncio.run(creator.create_account(
                service,
                username=str(p.get("username") or "") or None,
                email=str(p.get("email") or "") or None))
        except AccountExistsError as exc:
            return {"ok": False, "error": str(exc)}
        except AccountCheckpointPending as pending:
            cp = pending.checkpoint
            return {"ok": True, "status": "checkpoint",
                    "checkpoint_id": cp.id,
                    "kind": cp.kind.value,
                    "title": cp.title,
                    "instructions": cp.instructions,
                    "resume": f"accounts resume id={cp.id} confirm=true"}
        return {"ok": True, "status": account.status,
                "service": account.service,
                "username": account.username,
                "email": account.email,
                "notes": account.notes}
    if action == "rotate":
        refused = _confirm(p, "rotate")
        if refused:
            return refused
        service = str(p.get("service") or "").strip()
        username = str(p.get("username") or "").strip()
        if not service or not username:
            return {"ok": False,
                    "error": "rotate needs params.service and "
                             "params.username"}
        try:
            length = int(p.get("length", 32) or 32)
        except (TypeError, ValueError):
            length = 32
        cred = manager.rotate_credential_auto(service, username,
                                              length=length)
        return {"ok": True, "service": cred.service,
                "username": cred.username, "rotated": True,
                "note": "new password stored in the vault only — "
                        "apply it on the service's own "
                        "password-change page"}
    if action in ("deactivate", "delete"):
        refused = _confirm(p, action)
        if refused:
            return refused
        service = str(p.get("service") or "").strip()
        username = str(p.get("username") or "").strip()
        if not service or not username:
            return {"ok": False,
                    "error": f"{action} needs params.service and "
                             "params.username"}
        if action == "deactivate":
            manager.deactivate_account(service, username)
            return {"ok": True, "service": service,
                    "username": username, "deactivated": True}
        manager.delete_account(service, username)
        return {"ok": True, "service": service, "username": username,
                "deleted": True}
    return {"ok": False, "error": f"unhandled accounts action {action!r}"}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "temp_email",
        description=(
            "Grab a temporary email address for verification flows. "
            "('get me a temp email', 'need an email for signup'). Keyless "
            "providers (1secmail, GuerrillaMail). Use temp_email_code to "
            "wait for the verification code."
        ),
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def temp_email(*, provider: str = "") -> dict[str, Any]:
        from ..accounts.temp_mail import grab_address_cascade
        try:
            a = grab_address_cascade([provider] if provider else None)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "address": a.address, "login": a.login,
                "domain": a.domain, "provider": a.provider,
                "token": a.token}

    @registry.register(
        "temp_email_code",
        description=(
            "Wait for a verification code on a temp email address. "
            "Pass the dict from temp_email. Returns the extracted code."
        ),
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def temp_email_code(email_info: dict[str, Any], *,
                        sender_hint: str = "",
                        timeout_s: float = 180) -> dict[str, Any]:
        from ..accounts.temp_mail import TempAddress, wait_code
        addr = TempAddress(
            address=email_info.get("address", ""),
            login=email_info.get("login", ""),
            domain=email_info.get("domain", ""),
            provider=email_info.get("provider", "1secmail"),
            token=email_info.get("token", ""))
        code = wait_code(addr, sender_hint=sender_hint, timeout_s=timeout_s)
        return {"ok": bool(code), "code": code or ""}

    @registry.register(
        "temp_sms_number",
        description=(
            "Grab a temporary phone number for SMS verification. "
            "('get me a temp number', 'need a number for verification'). "
            "Keyless providers. Use temp_sms_code to wait for the code."
        ),
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def temp_sms_number(*, country: str = "us",
                        provider: str = "") -> dict[str, Any]:
        from ..accounts.temp_sms import grab_number_cascade
        try:
            n = grab_number_cascade(
                country=country,
                providers=[provider] if provider else None)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        # grab_number_cascade returns a TempNumber or dict — normalize
        if hasattr(n, "number"):
            return {"ok": True, "number": n.number, "masked": n.masked,
                    "country": n.country, "provider": n.provider,
                    "inbox_id": n.inbox_id}
        return {"ok": True, **dict(n)}

    @registry.register(
        "temp_sms_code",
        description=(
            "Wait for an SMS verification code on a temp number. "
            "Pass the dict from temp_sms_number. Returns the code."
        ),
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def temp_sms_code(number_info: dict[str, Any], *,
                      sender_hint: str = "",
                      timeout_s: float = 180) -> dict[str, Any]:
        from ..accounts.temp_sms import wait_code
        try:
            code = wait_code(number_info, sender_hint=sender_hint,
                             timeout_s=timeout_s)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {"ok": bool(code), "code": code or ""}

    @registry.register(
        "accounts",
        description=(
            "The owner's accounts — vault, creator, manager. Actions: "
            "status (locked/unlocked + counts + pending checkpoints); "
            "list (service/username/type, no secrets — params.service, "
            "tag, active_only); health (local issues; probe=true runs "
            "the server-side sweep); default (get/set/clear the "
            "default account for a service); create (params.service, "
            "username, email — needs confirm=true; a CAPTCHA or "
            "missing owner identity pauses on a checkpoint instead of "
            "failing); pending (checkpoints waiting on the owner); "
            "resume / cancel (params.id, confirm=true); rotate "
            "(vault-only fresh password, confirm=true — apply it on "
            "the site yourself); profiles / profile (named identity "
            "profiles, no secrets); identity (show, or set with "
            "name+email); deactivate / delete (confirm=true). "
            "Passwords are never returned and never accepted here — "
            "use `nm account store-login` / `nm account login` for "
            "those. No caps by default (NM_ACCOUNTS_MAX_LIST, "
            "0=unlimited)."
        ),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — " + " | ".join(ACCOUNTS_ACTIONS),
            "service": "str — service name",
            "username": "str — account username",
            "tag": "str — list filter tag",
            "email": "str — create / identity email",
            "name": "str — identity name / profile name",
            "phone": "str — identity phone (optional)",
            "id": "str — checkpoint id (resume/cancel)",
            "note": "str — note recorded on resume/cancel",
            "length": "int — rotate password length (default 32)",
            "clear": "bool — default: clear instead of set",
            "probe": "bool — health: run the server-side sweep",
            "confirm": "bool — required for mutating actions",
            "active_only": "bool — list: only active accounts",
            "sub_action": "str — department sub-action: health|qa|metrics|learning|doctor|speed-proof|fairness|demo|specialists|capabilities|status|self-test",
        },
    )
    def accounts(action: Any = 'status', service: Any = None, username: Any = None,
            tag: Any = None, email: Any = None, name: Any = None, phone: Any = None,
            id: Any = None, note: Any = None, length: Any = None, clear: Any = None,
            probe: Any = None, confirm: Any = None, active_only: Any = None,
            sub_action: Any = None) -> dict[str, Any]:
        _params = {k: v for k, v in {"service": service, "username": username, "tag": tag, "email": email, "name": name, "phone": phone, "id": id, "note": note, "length": length, "clear": clear, "probe": probe, "confirm": confirm, "active_only": active_only, "sub_action": sub_action}.items()
                   if v is not None}
        return accounts_tool(action, _params, registry.context)


# Wave 155: composed parity query over the accounts organ.
ACCOUNTS_QUERY_ACTIONS = (
    "status", "home", "actions", "limits", "list", "health",
    "default", "profiles", "profile", "identity", "pending",
    "create", "resume", "cancel", "rotate", "deactivate",
    "delete", "department")
_ACCOUNTS_CATALOGUE = (
    ("status", "vault locked/unlocked, counts, pending checkpoints"),
    ("home", "actions and provenance, no vault read"),
    ("actions", "paged action catalogue"),
    ("limits", "list cap, 0 = unlimited"),
    ("list", "accounts paged, service/username/type, no secrets"),
    ("health", "local issues paged; probe=true server sweep"),
    ("default", "get/set/clear default account for a service"),
    ("profiles", "identity profiles paged, no secrets"),
    ("profile", "one profile and its credentials, no secrets"),
    ("identity", "show owner identity, or set with name+email"),
    ("pending", "creation checkpoints waiting on the owner"),
    ("create", "create an account, confirm=true, may checkpoint"),
    ("resume", "resume a checkpoint, confirm=true"),
    ("cancel", "cancel a checkpoint, confirm=true"),
    ("rotate", "fresh vault-only password, confirm=true"),
    ("deactivate", "deactivate an account, confirm=true"),
    ("delete", "delete an account, confirm=true"),
    ("department", "department health/qa/metrics, no vault read"),
)
_ACCOUNTS_READS = ("status", "home", "actions", "limits",
                   "department")
_ACCOUNTS_CONFIRM = ("create", "resume", "cancel", "rotate",
                     "deactivate", "delete")


def _ac_err(kind: str, msg: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg, **extra}


def _ac_page(rows: list, limit: int, offset: int) -> dict[str, Any]:
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def accounts_query(action: str = "status", *, context: Any = None,
                   context_factory: Any = None, service: str = "",
                   username: str = "", tag: str = "",
                   email: str = "", name: str = "",
                   phone: str = "", checkpoint_id: str = "",
                   note: str = "", sub_action: str = "health",
                   length: Any = 32, confirm: Any = False,
                   clear: Any = False, probe: Any = False,
                   active_only: Any = True, limit: Any = 20,
                   offset: Any = 0) -> dict[str, Any]:
    """Composed accounts surface: one organ, every surface.

    Validation before any vault/store/network touch; catalogue
    actions read nothing. Usernames, identity and every write are
    POST-only at the endpoint. Passwords are never accepted or
    returned here — store/login stay on the hidden-prompt CLI,
    exactly as the organ refuses them. ``context_factory`` is
    called only after validation, so an endpoint can defer
    opening the database until the request is known-good.
    """
    act = str(action or "status").strip().lower().replace("-", "_")
    if act in ("store", "login"):
        return _ac_err(
            "refused",
            "passwords and logins never go through this surface "
            f"— use `nm account {act}` (hidden prompt / browser)")
    if act not in ACCOUNTS_QUERY_ACTIONS:
        return _ac_err("bad_input",
                       f"unknown accounts action {act!r}",
                       actions=list(ACCOUNTS_QUERY_ACTIONS))
    for nm, val, lo in (("limit", limit, 1), ("offset", offset, 0),
                        ("length", length, 8)):
        if isinstance(val, bool) or not isinstance(val, int) \
                or val < lo:
            return _ac_err("bad_input",
                           f"{nm} must be an int >= {lo}")
    for nm, val in (("service", service), ("username", username),
                    ("tag", tag), ("email", email), ("name", name),
                    ("phone", phone), ("checkpoint_id",
                                       checkpoint_id),
                    ("note", note), ("sub_action", sub_action)):
        if not isinstance(val, str):
            return _ac_err("bad_input", f"{nm} must be a string")
    for nm, val in (("confirm", confirm), ("clear", clear),
                    ("probe", probe), ("active_only", active_only)):
        if not isinstance(val, bool):
            return _ac_err("bad_input", f"{nm} must be a boolean")
    if act in ("default", "create") and not service.strip():
        return _ac_err("bad_input", f"{act} needs service=<name>")
    if act in ("rotate", "deactivate", "delete") and not (
            service.strip() and username.strip()):
        return _ac_err("bad_input",
                       f"{act} needs service= and username=")
    if act in ("resume", "cancel") and not checkpoint_id.strip():
        return _ac_err("bad_input",
                       f"{act} needs checkpoint_id=<id>")
    if act == "profile" and not name.strip():
        return _ac_err("bad_input", "profile needs name=<profile>")
    if act == "identity" and bool(name.strip()) != bool(
            email.strip()):
        return _ac_err("bad_input",
                       "identity set needs both name and email")
    writing = act in _ACCOUNTS_CONFIRM or (
        act == "default" and (clear or username.strip())) or (
        act == "identity" and name.strip())
    if writing and confirm is not True:
        return _ac_err("refused",
                       f"accounts {act} is a mutating action — "
                       "pass confirm=true to run it")
    provenance = ("accounts organ: vault/creator/manager over the "
                  "owner database; listings carry service/"
                  "username/type only, secrets never leave the "
                  "vault")
    base = {"ok": True, "action": act, "provenance": provenance}
    if act in ("home", "actions", "limits"):
        rows = ([{"name": n, "note": d}
                 for n, d in _ACCOUNTS_CATALOGUE]
                if act != "limits" else [
                    {"name": "NM_ACCOUNTS_MAX_LIST",
                     "value": _env_cap("NM_ACCOUNTS_MAX_LIST"),
                     "note": "most accounts listed, 0 = unlimited"},
                    {"name": "rotate_length_default", "value": 32,
                     "note": "fresh password length, min 8"},
                ])
        return {**base, "catalogue": rows[offset:offset + limit],
                **_ac_page(rows, limit, offset),
                "actions": list(ACCOUNTS_QUERY_ACTIONS),
                "reads": list(_ACCOUNTS_READS),
                "post_only": [a for a in ACCOUNTS_QUERY_ACTIONS
                              if a not in _ACCOUNTS_READS]}
    if act == "department":
        result = accounts_tool(
            "department", {"sub_action": sub_action or "health"})
        if not result.get("ok", True):
            return _ac_err("bad_input",
                           str(result.get("error") or
                               "department failed"))
        return {**base, **result}
    ctx = context
    if ctx is None and context_factory is not None:
        try:
            ctx = context_factory()
        except Exception as exc:  # noqa: BLE001 - honest
            return _ac_err("unavailable",
                           f"accounts store unavailable: {exc}")
    if ctx is None or getattr(ctx, "db", None) is None:
        return _ac_err(
            "unavailable",
            "accounts needs a live context with the owner "
            "database; catalogue actions (home/actions/limits) "
            "work without one")
    params = {"service": service, "username": username,
              "tag": tag, "email": email, "name": name,
              "phone": phone, "id": checkpoint_id, "note": note,
              "length": length, "confirm": confirm,
              "clear": clear, "probe": probe,
              "active_only": active_only}
    try:
        result = accounts_tool(act, params, ctx)
    except Exception as exc:  # noqa: BLE001 - honest, never faked
        kind = {"NotFound": "not_found",
                "VaultLockedError": "unavailable",
                "AccountExistsError": "refused",
                "ValueError": "bad_input"}.get(
                    type(exc).__name__, "upstream")
        return _ac_err(kind, str(exc) or type(exc).__name__)
    if not result.get("ok"):
        msg = str(result.get("error") or "accounts failed")
        kind = ("refused" if "confirm=true" in msg
                or "already" in msg.lower()
                else "unavailable" if "locked" in msg.lower()
                or "passphrase" in msg.lower()
                or "credential" in msg.lower()
                else "not_found" if "not found" in msg.lower()
                or "no such" in msg.lower()
                else "bad_input" if "needs" in msg
                else "upstream")
        return _ac_err(kind, msg)
    out = {**base, **result}
    for key in ("accounts", "profiles", "pending", "issues",
                "credentials"):
        rows = result.get(key)
        if isinstance(rows, list):
            out[key] = rows[offset:offset + limit]
            out.update(_ac_page(rows, limit, offset))
            break
    return out


def format_accounts_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity. No secrets, ever."""
    if not out.get("ok"):
        return f"Accounts: {out.get('error') or 'failed'}"
    act = out.get("action")
    if act in ("home", "actions", "limits"):
        lines = ["Accounts — vault, creator, manager"]
        lines += [f"• {r['name']}: {r.get('note', '')}"
                  for r in out.get("catalogue", [])]
        if out.get("has_more"):
            lines.append(
                f"… {out['total'] - out['offset'] - out['count']} "
                "more")
        return "\n".join(lines)
    if act == "status":
        if not out.get("unlocked"):
            return ("Accounts: vault locked — "
                    f"{out.get('locked_reason') or 'no credential'}")
        stats = out.get("stats") or {}
        return (f"Accounts: vault unlocked, "
                f"{stats.get('active_credentials', '?')} active, "
                f"{out.get('pending_checkpoints', 0)} pending "
                "checkpoints")
    if act == "list":
        lines = [f"Accounts ({out.get('total', 0)}):"]
        lines += [f"• {r['service']}/{r['username']}"
                  for r in out.get("accounts", [])]
        if out.get("has_more"):
            lines.append("… more — next page")
        return "\n".join(lines)
    if act == "pending":
        lines = [f"Pending checkpoints ({out.get('total', 0)}):"]
        lines += [f"• {r.get('service', '?')} — "
                  f"{r.get('title') or r.get('kind', '?')}"
                  for r in out.get("pending", [])]
        return "\n".join(lines)
    if act == "health":
        return (f"Accounts health: {out.get('total', 0)} "
                "local issue(s)")
    if act in ("create", "resume"):
        return (f"Accounts {act}: {out.get('status', 'done')} "
                f"{out.get('service', '')} "
                f"{out.get('username', '')}").strip()
    return f"Accounts {act}: done"
