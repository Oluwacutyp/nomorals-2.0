"""Service connector bridge: all 28 service connectors as spine tools.

The connectors in nomorals/connectors/ (GitHub, Gmail, Binance, Mono,
Plaid, Spotify, Notion, ...) existed but were invisible to the brain —
no tool exposed them. This module bridges them into the tool registry
so plain language reaches every service: "check my Binance balance",
"list my GitHub repos", "send 5k to Mama via Mono".

Design:
- service_list: every connector + its callable actions (discovered live)
- service_call: connector + action + params -> real method call
- service_status: health check with self-heal attempt
- Money-movement actions require the finance capability (owner-only);
  read actions need network. The brain sees the filtered list.
- Failures are honest: unknown connector/action, auth missing, or
  service errors all return structured errors, never fake success.
"""

from __future__ import annotations

import inspect
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

# Lifecycle / internal methods never exposed as actions.
_LIFECYCLE = {
    "connect", "disconnect", "status", "test_connection",
    "resume_checkpoint", "begin_link",
}

# Actions that move money or mutate critical state: owner-only.
# Matched as whole name tokens, never substrings: substring matching
# both missed real mutations (``book_flight``, ``delete_event``,
# ``cancel_orders`` contain no money verb) and gated innocent reads
# (``list_orders``, ``get_payment_methods`` contain "order"/"pay").
_SENSITIVE_VERBS = frozenset({
    # Money movement.
    "send", "transfer", "withdraw", "deposit", "trade", "order",
    "buy", "sell", "pay", "charge", "refund", "payout",
    "checkout", "purchase", "subscribe", "unsubscribe",
    "confirm", "finalize", "fund", "initialize", "initiate",
    "place", "reverse",
    # Booking / destructive / mutating actions on a connected
    # account. Creating, updating or deleting state on the owner's
    # external accounts is owner-only, same as moving money.
    "book", "cancel", "create", "update", "edit", "delete",
    "remove", "destroy", "terminate", "revoke", "close",
    # Residual verbs found by auditing every connector action:
    # trading (``open_position``), cards (``block_card``,
    # ``reveal_card``), publishing/messaging (``post_tweet``,
    # ``publish_listing``, ``make_call``), code/hosting
    # (``merge_pull_request``, ``push_code``, ``add_deploy_key``,
    # ``provision``), account linking and credential/session
    # setters (``link_account``, ``set_session_cookies``,
    # ``set_webhook``), uploads, generation (spends credits),
    # and engine/process control (``goldenswing_start``,
    # ``start_signal_engine``).
    "add", "answer", "backup", "block", "comment", "compose",
    "contact", "force", "generate", "ingest", "leave", "link",
    "login", "make", "mark", "merge", "modify", "move", "open",
    "pause", "play", "post", "print", "provision", "publish",
    "push", "quarantine", "reauthorise", "reauthorize", "record",
    "request", "retry", "reveal", "rotate", "select", "set",
    "start", "stop", "submit", "sync", "trash", "unblock",
    "unlink", "upload",
})

# Read actions stay ungated even when a later token is a sensitive
# noun (``list_orders``, ``get_payment_methods``). A strong
# mutation verb after the read prefix still gates
# (``get_and_delete_x``), so the prefix cannot launder a write.
_READ_PREFIXES = frozenset({
    "get", "list", "search", "query", "read", "lookup", "verify",
    "parse", "format", "normalize", "summarize", "download",
    "export",
})
_STRONG_MUTATIONS = frozenset({
    "send", "transfer", "withdraw", "book", "cancel", "create",
    "update", "edit", "delete", "remove", "destroy", "terminate",
    "revoke", "close", "publish", "upload", "merge", "push",
    "provision", "fund", "reverse",
})

# Known pure reads whose names carry no read prefix (audited
# against every connector class). Anything not recognised as a
# read below is sensitive by default: an unknown verb must fail
# closed, never slip through because nobody listed it yet.
_READ_ACTIONS = frozenset({
    "account_id", "audit_log", "authorize_url", "balance",
    "can_provision", "capabilities", "client_id",
    "connect_instructions", "connect_url", "connected_accounts",
    "deals", "health_check", "healthy_proxies",
    "idempotency_key_for", "link_instructions", "linked_accounts",
    "now_playing", "playlist_tracks", "poll_statement_pdf",
    "prepare_listing", "product_payload", "resolve",
    "selected_account", "stats", "stream_url", "test_auth",
    "token_health", "user_tracks",
})


def _action_tokens(action: str) -> list[str]:
    """Split an action name into lowercase word tokens.

    Handles snake_case, kebab-case and camelCase so ``bookFlight``
    and ``book_flight`` classify identically.
    """
    import re

    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(action or ""))
    return [t for t in re.split(r"[^A-Za-z]+", spaced.lower()) if t]


def _is_sensitive(action: str) -> bool:
    """True unless the action is recognisably a pure read.

    Fail-closed by construction: known read prefixes / exact
    read names are ungated, every listed mutation verb gates,
    and an unrecognised verb gates too — a future connector
    action cannot become callable by restricted audiences
    merely because its verb was never added to a list.
    """
    name = str(action or "").strip().lower()
    if name in _READ_ACTIONS:
        return False
    tokens = _action_tokens(action)
    if not tokens:
        return True
    # ``s3_download`` tokenises to ["s", "download"]; allow a
    # short namespace token before the read prefix.
    head = tokens[0]
    if head not in _READ_PREFIXES and len(tokens) > 1 \
            and len(head) <= 3 and tokens[1] in _READ_PREFIXES:
        head = tokens[1]
    if head in _READ_PREFIXES:
        return any(t in _STRONG_MUTATIONS for t in tokens[1:])
    if any(t in _SENSITIVE_VERBS for t in tokens):
        return True
    if tokens[-1] in ("status", "history"):
        return False
    return True


def _finance_granted(context: Any) -> bool:
    """True only when the context visibly grants finance.

    Fail-closed: no context, no capabilities object, a grant check
    that raises, or an unrecognised grant shape all refuse. The
    real AgentContext always carries a CapabilitySet (owner turns
    carry the full grant), so a missing grant means the call did
    not arrive through an owner-scoped turn and must not move
    money or mutate a connected account.
    """
    caps = getattr(context, "capabilities", None)
    if caps is None:
        return False
    from ..core.policy import Capability

    grants = getattr(caps, "grants", None)
    if callable(grants):
        try:
            return bool(grants(Capability.FINANCE))
        except Exception:  # noqa: BLE001 - fail closed
            return False
    try:
        return Capability.FINANCE in caps or "*" in caps
    except Exception:  # noqa: BLE001 - fail closed
        return False


def _discover_actions(connector_id: str) -> list[dict[str, Any]]:
    """Public callable actions on a connector class (no instance needed)."""
    from ..connectors.registry import get_connector
    cls = get_connector(connector_id)
    actions = []
    for name, member in inspect.getmembers(cls, predicate=inspect.isfunction):
        if name.startswith("_") or name in _LIFECYCLE:
            continue
        try:
            sig = inspect.signature(member)
        except (ValueError, TypeError):
            continue
        params = [
            p for p in sig.parameters
            if p not in ("self", "cls")
        ]
        actions.append({
            "action": name,
            "params": params,
            "sensitive": _is_sensitive(name),
            "doc": (inspect.getdoc(member) or "")[:200],
        })
    return sorted(actions, key=lambda a: a["action"])


def _get_connector_instance(connector_id: str, context: Any) -> Any:
    """Instantiate with vault credentials; connect if needed.

    The vault comes from the context when one is attached; otherwise
    it is opened through the one unlock path
    (:func:`nomorals.accounts.vault.open_vault` — owner seal, power
    key, or legacy passphrase).  A locked vault raises
    ``VaultLockedError`` naming every source checked — the caller
    surfaces it as an honest error.
    """
    from ..connectors.registry import create_connector
    vault = getattr(context, "vault", None)
    if vault is None:
        from ..accounts.vault import open_vault
        vault = open_vault(getattr(context, "db", None), context=context,
                           actor="services")
    inst = create_connector(connector_id, vault)
    return inst


def register(registry: Any) -> None:
    @registry.register(
        "service_list",
        description=(
            "List every connected service and its callable actions. "
            "Returns connector ids, descriptions, and per-action param lists. "
            "Use this to discover what a service can do before calling it."
        ),
        capability="net.out",
        parameters={},
    )
    def service_list() -> dict[str, Any]:
        from ..connectors.registry import list_connectors
        out = []
        for info in list_connectors():
            cid = info["id"]
            try:
                actions = _discover_actions(cid)
            except Exception as exc:  # noqa: BLE001
                actions = []
                _log.warning("action discovery failed for %s: %s", cid, exc)
            out.append({**info, "actions": actions})
        return {"ok": True, "services": out, "count": len(out)}

    @registry.register(
        "service_call",
        description=(
            "Call an action on a service connector. Args: connector "
            "(e.g. 'github', 'binance', 'mono'), action (from service_list), "
            "params (dict of action arguments). Read actions run directly; "
            "money-movement actions need the finance capability and may "
            "require confirmation. Returns the real service result or an "
            "honest error — never fake data."
        ),
        capability="net.out",
        parameters={
            "connector": "str — connector id, e.g. 'github'",
            "action": "str — action name from service_list",
            "params": "dict — action arguments",
        },
    )
    def service_call(connector: str = "",
                     action: str = "",
                     params: dict | None = None) -> dict[str, Any]:
        # Tools read the per-call context from the registry (the
        # ``context=`` call kwarg is the override seam, never a tool
        # parameter — declaring it here made every call fail
        # validation with a missing positional argument).
        context = registry.context
        from ..connectors.registry import create_connector, get_connector
        from ..core.errors import ToolError
        if not isinstance(connector, str) or not isinstance(action, str) \
                or not connector or not action:
            raise ToolError("service_call needs connector and action")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return {
                "ok": False,
                "error_code": "bad_input",
                "error": (
                    f"params for '{action}' must be a dict of action "
                    f"arguments, got {type(params).__name__}"
                ),
            }
        # Capability check: sensitive actions need finance
        # (owner-only), fail-closed when no grant is visible.
        if _is_sensitive(action) and not _finance_granted(context):
            return {
                "ok": False,
                "error_code": "finance_capability_required",
                "error": (
                    f"action '{action}' moves money or mutates critical "
                    "state — owner finance capability required"
                ),
            }
        try:
            cls = get_connector(connector)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        # Validate the action exists and isn't lifecycle/private.
        valid = {a["action"] for a in _discover_actions(connector)}
        if action not in valid:
            return {
                "ok": False,
                "error": f"unknown action '{action}' for '{connector}'",
                "valid_actions": sorted(valid),
            }
        # Public actions need no credential and no vault: build the
        # connector without opening the vault (a locked vault must not
        # block a keyless read) and skip the connect gate entirely.
        # Every other action keeps the existing gate below.
        if action in set(getattr(cls, "PUBLIC_ACTIONS", ()) or ()):
            try:
                inst = create_connector(connector, None)
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"connector init failed: {exc}"}
        else:
            try:
                inst = _get_connector_instance(connector, context)
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"connector init failed: {exc}"}
            # Ensure connected; try to connect from vault credentials.
            try:
                st = inst.status()
                connected = bool(getattr(st, "connected", False))
            except Exception:  # noqa: BLE001
                connected = False
            if not connected:
                try:
                    res = inst.connect()
                    if not bool(getattr(res, "ok", False)):
                        return {
                            "ok": False,
                            "error": (
                                f"'{connector}' not connected: "
                                f"{getattr(res, 'message', 'auth missing')} — "
                                "connect the service first"
                            ),
                        }
                except Exception as exc:  # noqa: BLE001
                    return {"ok": False, "error": f"connect failed: {exc}"}
        try:
            fn = getattr(inst, action)
            result = fn(**params) if params else fn()
        except TypeError as exc:
            return {"ok": False, "error": f"bad params for '{action}': {exc}"}
        except Exception as exc:  # noqa: BLE001
            _log.warning("service_call %s.%s failed: %s",
                         connector, action, exc)
            return {"ok": False, "error": str(exc)}
        # Normalize to JSON-able.
        try:
            import json
            json.dumps(result)
            payload = result
        except (TypeError, ValueError):
            payload = {"result": str(result)}
        return {"ok": True, "connector": connector,
                "action": action, "result": payload}

    @registry.register(
        "connector_describe",
        description=(
            "Describe one service connector (or search all of them): "
            "identity, category, auth methods, provisionable kinds, "
            "feature inventory, and what it honestly cannot do. Args: "
            "connector (optional — omit to search), query (optional "
            "search text). Use this before service_call to know what a "
            "service can do and what it cannot."
        ),
        capability="net.out",
        parameters={
            "connector": "str — optional connector id, e.g. 'jumia'",
            "query": "str — optional search text, e.g. 'pay'",
        },
    )
    def connector_describe(connector: str = "",
                           query: str = "") -> dict[str, Any]:
        from ..connectors.registry import (
            describe_connector,
            search_connectors,
        )
        if connector:
            try:
                return {"ok": True,
                        "connector": describe_connector(connector)}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": str(exc)}
        return {"ok": True, "connectors": search_connectors(query or "")}

    @registry.register(
        "service_status",
        description=(
            "Health check for service connectors. Args: connector (optional "
            "— omit for all). Tests the live connection and attempts a "
            "self-heal reconnect on failure. Reports honest status per "
            "service: connected, degraded, or down with the reason."
        ),
        capability="net.out",
        parameters={
            "connector": "str — optional connector id; omit for all",
        },
    )
    def service_status(connector: str = "") -> dict[str, Any]:
        context = registry.context
        from ..connectors.registry import list_connectors
        targets = (
            [connector] if connector
            else [c["id"] for c in list_connectors()]
        )
        out = []
        for cid in targets:
            try:
                inst = _get_connector_instance(cid, context)
                # Configured vs live-proven are different facts: a
                # vaulted credential with a failing live check is
                # "down", not "not configured".
                configured = False
                loader = getattr(inst, "_load_credential", None)
                if callable(loader):
                    try:
                        configured = loader() is not None
                    except Exception:  # noqa: BLE001 - best-effort
                        configured = False
                ok = bool(inst.test_connection())
                if not ok:
                    # Self-heal: one reconnect attempt.
                    try:
                        res = inst.connect()
                        ok = bool(getattr(res, "ok", False)
                                  and inst.test_connection())
                    except Exception:  # noqa: BLE001
                        ok = False
                if not configured:
                    state = "not_configured"
                elif ok:
                    state = "connected"
                else:
                    state = "down"
                out.append({"connector": cid,
                            "status": state,
                            "configured": configured,
                            "healed": ok})
            except Exception as exc:  # noqa: BLE001
                out.append({"connector": cid, "status": "down",
                            "configured": False,
                            "error": str(exc)[:200]})
        return {"ok": True, "services": out}
