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
- Classification is default-deny: only explicitly read-shaped
  actions run without the finance capability; every other action
  (money movement, mutation, or a verb nobody has classified yet)
  is owner-only. The brain sees the filtered list.
- Failures are honest: unknown connector/action, auth missing, or
  service errors all return structured errors, never fake success.
"""

from __future__ import annotations

import inspect
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

# Lifecycle / internal methods never exposed as actions. The
# inherited base-connector actions (``provision`` creates things and
# hands back secrets, ``select_account`` pins the credential,
# ``request_human`` pauses for a human step, ``connect_url`` mints
# an OAuth authorize URL) are lifecycle too, not callable actions.
_LIFECYCLE = {
    "connect", "disconnect", "status", "test_connection",
    "resume_checkpoint", "begin_link",
    "provision", "select_account", "request_human", "connect_url",
}

# Default-deny classification. A verb allowlist of *sensitive*
# actions fails open: every mutating/money action whose verb nobody
# listed yet (``open_position``, ``confirm_payment_intent``,
# ``merge_pull_request``, ``post_tweet``, ``s3_upload``,
# ``make_call``, ``initialize_transaction`` ...) skipped the finance
# gate entirely, including with no capabilities at all. So the
# allowlist is inverted: only an explicitly read-shaped action is
# non-sensitive, and everything else -- known mutation, unknown
# verb, concatenated name (``bookflight``), empty name -- is
# owner-only until a human classifies it as a read.
#
# A read is either an exact known read action name, or a name whose
# first token is a read verb and whose remaining tokens carry no
# mutating verb (so ``list_orders`` / ``get_payment_methods`` /
# ``list_open_orders`` / ``list_transfer_events`` stay reads, while
# ``get_or_create_account`` / ``search_and_delete`` /
# ``check_and_mark`` do not sneak through on a read prefix).
_READ_VERBS = frozenset({
    "get", "list", "search", "fetch", "read", "view", "show",
    "find", "lookup", "query", "describe", "check", "count",
    "summarize", "verify", "parse", "format", "normalize",
    "resolve", "estimate", "calculate", "preview",
    "inspect", "browse", "ping", "can", "is", "has",
})

# Exact read actions whose names carry no read verb. Audited
# against the connector inventory; secret-bearing lookalikes
# (``healthy_proxies`` returns proxy auth, ``account_id`` is the
# vault username, ``connected_accounts`` lists usernames/scopes,
# ``stream_url`` / ``authorize_url`` hand out usable URLs) are
# deliberately absent and stay owner-only.
_READ_ACTIONS = frozenset({
    "balance", "can_provision", "capabilities", "container_status",
    "deals", "deals_history", "feed_status", "goldenswing_status",
    "health_check", "history", "now_playing", "orders_history",
    "playlist_tracks", "s3_list", "token_health", "user_tracks",
})

# Mutating verbs that veto a read prefix. Nouns that merely name
# the thing read (``order``, ``payment``, ``transfer`` in
# ``list_transfer_events``, ``open`` in ``list_open_orders``,
# ``post`` in ``get_post``, ``book`` in ``get_book``) are not
# here; the veto is for a second verb doing work. A mutation
# verb in first position needs no veto: it is not a read verb,
# so default-deny already gates it.
_MUTATING_TOKENS = frozenset({
    "accept", "activate", "add", "answer", "approve", "archive",
    "authenticate", "authorize", "authorise", "backup", "ban",
    "block", "borrow", "burn", "buy", "cancel", "capture",
    "charge", "close", "comment", "compose", "confirm",
    "contact", "copy", "create", "deactivate", "decline",
    "delete", "deploy", "deposit", "destroy", "disable",
    "download", "duplicate", "edit", "enable", "export",
    "finalize", "follow", "force", "fund", "generate", "grant",
    "import", "include", "ingest", "initialize", "initiate",
    "invite", "kick", "leave", "lend", "like", "link", "lock",
    "login", "make", "mark", "merge", "migrate", "mint",
    "modify", "move", "mute", "pause", "pay", "place", "play",
    "print", "publish", "purge", "push", "refund", "register",
    "reject", "remove", "rename", "repay", "restart",
    "restore", "retry", "reveal", "reverse", "revoke", "rotate",
    "select", "sell", "send", "set", "share", "shutdown",
    "spend", "stake", "start", "stop", "submit", "subscribe",
    "swap", "sync", "terminate", "trade", "trash", "unblock",
    "unfollow", "unlink", "unlock", "unmute", "unsubscribe",
    "update", "upload", "void", "withdraw",
})

# Per-connector sensitive registry: read-shaped names that are
# owner-only on a specific connector because the "read" returns
# secret material, spends, or writes state. ``proxypool.get_proxy``
# returns a proxy URL with auth, same shape as
# ``healthy_proxies``; ``proxypool.health_check`` probes through
# proxies and records health on the pool; ``audd.recognize``
# uploads the audio file and spends recognition API;
# ``telegram.get_updates`` polls with an offset that acks/steals
# bot updates; ``twilio.lookup_number`` is billed per lookup;
# ``mono.get_identity`` returns the raw payload (may contain a
# BVN, masked view is ``summarize_identity``);
# ``mono.get_statement`` with ``output="pdf"`` starts a
# generation job. Generic names stay reads on other connectors.
_SENSITIVE_BY_CONNECTOR: dict[str, frozenset[str]] = {
    "audd": frozenset({"recognize"}),
    "mono": frozenset({"get_identity", "get_statement"}),
    "proxypool": frozenset(
        {"get_proxy", "healthy_proxies", "health_check"}),
    "telegram": frozenset({"get_updates"}),
    "twilio": frozenset({"lookup_number"}),
}


def _action_tokens(action: str) -> list[str]:
    """Split an action name into lowercase word tokens.

    Handles snake_case, kebab-case and camelCase so ``bookFlight``
    and ``book_flight`` classify identically. A concatenated name
    (``bookflight``) stays one unknown token, which default-deny
    treats as sensitive rather than guessing where words split.
    """
    import re

    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(action or ""))
    return [t for t in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if t]


def _is_read(action: str, connector: str = "") -> bool:
    tokens = _action_tokens(action)
    if not tokens:
        return False
    name = "_".join(tokens)
    if name in _SENSITIVE_BY_CONNECTOR.get(str(connector or ""), ()):
        return False
    if name in _READ_ACTIONS:
        return True
    if tokens[0] not in _READ_VERBS:
        return False
    if any(t in _MUTATING_TOKENS for t in tokens[1:]):
        return False
    # A conjunction starts a second clause: its verb must also be
    # a read verb, so noun/verb ambiguities the veto set cannot
    # carry (``post`` in ``get_post``, ``open`` in
    # ``list_open_orders``) still gate as ``get_and_post_tweet``
    # / ``list_and_open_position`` instead of laundering a write
    # behind a read prefix. ``get_and_list_orders`` stays a read.
    for i, token in enumerate(tokens[1:], start=1):
        if token in ("and", "or"):
            if i + 1 >= len(tokens) \
                    or tokens[i + 1] not in _READ_VERBS:
                return False
    return True


def _is_sensitive(action: str, connector: str = "") -> bool:
    """True unless the action is explicitly read-shaped.

    Default-deny: an action nobody has classified as a read is
    owner-only, so a new connector method can never reach a
    restricted context by having an unlisted verb.
    """
    return not _is_read(action, connector)


def _finance_granted(context: Any) -> bool:
    """True only when the context visibly grants finance.

    Fail-closed and shape-strict: no context, a ``capabilities``
    property that raises, no capabilities object, anything that is
    not a real :class:`CapabilitySet` (a dict like
    ``{"finance": False}``, a set, a list, or a string like
    ``"notfinance"`` whose containment check would substring-match),
    a grant check that raises, or a grant check returning anything
    other than the literal ``True`` (``"false"``, ``1``) all
    refuse. The real AgentContext always carries a CapabilitySet
    (owner turns carry the full grant), so a missing or malformed
    grant means the call did not arrive through an owner-scoped
    turn and must not move money or mutate a connected account.
    """
    try:
        caps = getattr(context, "capabilities", None)
    except Exception:  # noqa: BLE001 - fail closed
        return False
    if caps is None:
        return False
    try:
        from ..core.policy import Capability, CapabilitySet
    except Exception:  # noqa: BLE001 - fail closed
        return False
    if not isinstance(caps, CapabilitySet):
        return False
    try:
        return caps.grants(Capability.FINANCE) is True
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
            "sensitive": _is_sensitive(name, connector_id),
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
            "params (dict of action arguments). Explicitly read-shaped "
            "actions run directly; every other action needs the finance "
            "capability (owner-only) and may require confirmation. "
            "Returns the real service result or an "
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
        if _is_sensitive(action, connector) \
                and not _finance_granted(context):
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
