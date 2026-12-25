"""Arena justice department: cyber jail, council, support desk.

Wave 29 (builder D).  A standalone department beside the arena
engine (wave 26-28): it owns its own per-tenant state file
(``<data_dir>/<tenant-stem>/justice.json`` — the same root the
arena engine uses, so an integrator passes one ``data_dir``) and
moves money only through the canonical group-economy ledger.
No second money supply: fines, bail escrow and SLA credits are
treasury legs in :class:`GroupEconomy`, each carrying a derived
``op_id`` so a crash/retry replays the state transition while
the ledger dedupes every leg.

What lives here:

* **Cyber jail** — charges/cases, sentences with a permanent
  sentence ledger, virtual cells, restrictions the integrator
  enforces (``restrictions_for``), stacking, expiry tick.
* **Council + decrees** — tenant-local council seats (appointed
  by the group's own owner/admins, termed, rostered).  Decrees
  (amnesty, bail discount, sentence cap, jail lockdown, fine
  waiver, SLA boost) are *council* law: when a council is
  seated a decree needs a council majority; group admins only
  bootstrap decrees while no council sits.  Operational acts
  (sentence, pardon) accept council **or** group admin/owner —
  dual authority, neither cages the other.
* **Bail / pardon / appeal** — bail quoted from remaining time
  with a repeat-offender multiplier and decree discounts, held
  as treasury escrow, refunded (minus a fee) on surrender,
  refunded in full on pardon/amnesty/appeal-release, forfeited
  if the bail window lapses.  Appeals are decided by someone
  other than the sentencer; nobody sentences or pardons
  themselves; the group owner is protected from council
  sentencing (tenant sovereignty).
* **Support tickets** — an AI-triaged queue (deterministic
  classifier, injectable brain callable with a labelled
  fallback), duplicate detection, priority/SLA-risk queue
  order, first-response + resolution SLAs, warn/breach/
  auto-escalate/credit on tick, auto-notify on resolve with
  CSAT buttons, reopen window, SLA report.

Multi-tenant authority is the tenancy law, unchanged: roles are
``group_owner`` / ``group_admin`` / ``moderator`` / ``member`` /
``stranger`` in *this* tenant.  ``system_owner`` alone has no
standing in a stranger's group, and bare ``"owner"`` is refused
as ambiguous (the arena engine's rule).  Council standing comes
from a live seat in this tenant's roster, never from a platform
role claim.

Exactly-once: every mutation takes an ``op_id``; a retry
replays the stored receipt (``duplicate=True``) and moves no
money, writes no audit entry and emits no notification twice.
Reusing an ``op_id`` for a *different* operation is an
``op_id_conflict``, never a silent replay of the wrong act.
Every executed mutation — success or refusal — appends exactly
one hash-chained audit entry (``verify_audit`` recomputes the
chain from genesis).  Notifications are intents in the arena
shape (``{member, kind, text, event_key}``) for the shared
notification ledger; this module sends nothing itself.

Buttons: declared menus render as WhatsApp buttons/list,
Telegram inline keyboard and numbered text from one model
(surface parity), with an interactive spec for the wave-28
bound-button registry.  Fake transport only in tests; no
network anywhere in this module.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from ..community.department import safe_group_stem
from ..community.group_economy import GroupEconomy, canonical_member_key
from ..community.tenancy import Principal, can, tenant_id_of

__all__ = [
    "Justice", "JusticeError", "DECREE_KINDS", "TICKET_CATEGORIES",
    "TICKET_PRIORITIES", "JUSTICE_MENUS", "ai_triage",
    "render_buttons", "parse_button", "bind_buttons",
    "normalize_role",
    "DEFAULT_JUSTICE_CONFIG",
]

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows host
    fcntl = None  # type: ignore[assignment]

_DATA_DIR = Path.home() / ".devon" / "arena"
_GENESIS = "0" * 64
_RECEIPT_CAP = 2000

#: Role vocabulary is tenant-local and explicit.  Bare "owner"
#: is deliberately NOT an alias (arena rule): it is ambiguous
#: between the system owner — never a tenant principal — and
#: the group's owner.
_ROLE_ALIASES = {
    "admin": "group_admin", "group_owner": "group_owner",
    "group_admin": "group_admin", "moderator": "moderator",
    "member": "member", "stranger": "stranger",
    "system_owner": "system_owner",
}
_ADMIN_ROLES = ("group_owner", "group_admin")
_STAFF_ROLES = ("group_owner", "group_admin", "moderator")
_MEMBER_ROLES = _STAFF_ROLES + ("member",)

DECREE_KINDS = ("amnesty", "bail_discount", "sentence_cap",
                "jail_lockdown", "fine_waiver", "sla_boost")
TICKET_CATEGORIES = ("billing", "technical", "safety",
                     "account", "general")
TICKET_PRIORITIES = ("critical", "high", "normal", "low")
_PRIORITY_WEIGHT = {"critical": 400, "high": 300,
                    "normal": 200, "low": 100}

DEFAULT_JUSTICE_CONFIG: dict[str, Any] = {
    "council": {"max_seats": 7, "term_days": 30},
    "jail": {
        "cell_capacity": 4,
        "max_sentence_minutes": 10080,       # 7 days
        "bail_base": 50, "bail_per_minute": 2,
        "bail_fee_pct": 10,                  # kept on surrender
        "bail_window_hours": 72,
        "appeal_window_hours": 48,
        "fine_max": 100000,
        "restrictions": ["work", "markets", "club", "heist",
                         "rob", "spray"],
    },
    "support": {
        # priority -> [first-response minutes, resolution minutes]
        "sla_minutes": {"critical": [15, 240], "high": [60, 1440],
                        "normal": [240, 4320], "low": [1440, 10080]},
        "reopen_window_hours": 72,
        "sla_credit": 25,
        "auto_assign": True,
    },
}

# field -> (min, max) for numeric config leaves, by section.
_CONFIG_BOUNDS: dict[str, dict[str, tuple[float, float]]] = {
    "council": {"max_seats": (1, 51), "term_days": (1, 3650)},
    "jail": {"cell_capacity": (1, 1000),
             "max_sentence_minutes": (1, 525600),
             "bail_base": (0, 10_000_000),
             "bail_per_minute": (0, 1_000_000),
             "bail_fee_pct": (0, 90),
             "bail_window_hours": (1, 8760),
             "appeal_window_hours": (1, 8760),
             "fine_max": (0, 100_000_000)},
    "support": {"reopen_window_hours": (1, 8760),
                "sla_credit": (0, 1_000_000)},
}


class JusticeError(RuntimeError):
    """Malformed justice/vault call (bad tenant, bad state...)."""


class _Refuse(Exception):
    def __init__(self, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.extra = extra


def normalize_role(role: Any) -> str:
    """Tenant-local role, or ``""`` for unknown/ambiguous.

    Bare ``"owner"`` normalizes to ``""`` on purpose: callers
    must say ``group_owner`` (this room's principal) or
    ``system_owner`` (refused tenant standing)."""
    return _ROLE_ALIASES.get(str(role or "").strip().lower(), "")


def _fp(op: str, *parts: Any) -> str:
    raw = json.dumps([op, *parts], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _notify(member: str, kind: str, text: str,
            event_key: str) -> dict[str, Any]:
    return {"member": member, "kind": kind, "text": text,
            "event_key": event_key}


def _clean_text(value: Any, limit: int = 500) -> str:
    return str(value or "").strip()[:limit]


def _member_key(member: Any) -> str:
    """Canonical key, or "" for empty/pseudo members.  Callers
    check inside the operation so a bad member is an audited
    refusal dict, never an exception escaping the surface."""
    key = canonical_member_key(member)
    if not key or key.startswith(("bank:", "jackpot:")):
        return ""
    return key


def _require_key(key: str, what: str = "member") -> str:
    if not key:
        raise _Refuse("bad_member", detail=f"bad {what}")
    return key


# ── authority ────────────────────────────────────────────────────

def _require_role(role: Any, allowed: tuple[str, ...],
                  what: str) -> str:
    mapped = normalize_role(role)
    if mapped not in allowed:
        raise _Refuse(
            "not_authorized", role=mapped or str(role or ""),
            detail=f"{what} needs one of {list(allowed)} in "
                   f"this tenant; the system owner alone has "
                   f"no standing in another group's room")
    return mapped


def _require_admin(tenant: str, actor: str, role: Any) -> str:
    """Group owner/admin via the tenancy ``can()`` law."""
    mapped = normalize_role(role)
    principal = Principal(user_id=actor, role=mapped,
                          tenant_id=tenant,
                          source="platform_status", verified=True)
    decision = can(principal, "tenant.configure",
                   tenant_id=tenant)
    if not decision.allowed:
        raise _Refuse("not_admin", detail=decision.reason)
    return mapped


def _council_seats(state: dict[str, Any],
                   now: float) -> dict[str, dict[str, Any]]:
    """Live council seats: member key -> seat record."""
    out: dict[str, dict[str, Any]] = {}
    for seat in (state.get("council") or {}).get("seats", []):
        if seat.get("removed_at"):
            continue
        if float(seat.get("term_end") or 0) <= now:
            continue
        out[str(seat["member"])] = seat
    return out


def _authority(state: dict[str, Any], actor: str, role: Any,
               now: float) -> str:
    """``council`` | ``admin`` | ``moderator`` | ``member`` | ``""``.

    Council standing is a live seat in this tenant; admin
    standing is the platform role in this tenant.  Either one
    alone is operational authority; neither implies the other.
    """
    if actor in _council_seats(state, now):
        return "council"
    mapped = normalize_role(role)
    if mapped in _ADMIN_ROLES:
        return "admin"
    if mapped == "moderator":
        return "moderator"
    if mapped == "member":
        return "member"
    return ""


def _require_council_or_admin(state: dict[str, Any], actor: str,
                              role: Any, now: float,
                              what: str) -> str:
    auth = _authority(state, actor, role, now)
    if auth not in ("council", "admin"):
        raise _Refuse(
            "not_authorized", authority=auth or "none",
            detail=f"{what} needs a seated council member or "
                   f"this group's owner/admin")
    return auth


def _require_staff(state: dict[str, Any], actor: str, role: Any,
                   now: float, what: str) -> str:
    auth = _authority(state, actor, role, now)
    if auth not in ("council", "admin", "moderator"):
        raise _Refuse("not_authorized", authority=auth or "none",
                      detail=f"{what} needs council, group "
                             f"admin/owner or moderator")
    return auth


# ── config ───────────────────────────────────────────────────────

def _resolve_config(overrides: dict[str, Any] | None,
                    defaults: dict[str, Any]) -> dict[str, Any]:
    cfg = copy.deepcopy(defaults)
    for section, values in (overrides or {}).items():
        if section in cfg and isinstance(values, dict) and \
                isinstance(cfg[section], dict):
            for key, value in values.items():
                # dict-valued leaves (the SLA table) merge per
                # key: patching one priority must not delete
                # the other three.
                if isinstance(value, dict) and \
                        isinstance(cfg[section].get(key), dict):
                    merged = dict(cfg[section][key])
                    merged.update(copy.deepcopy(value))
                    cfg[section][key] = merged
                else:
                    cfg[section][key] = copy.deepcopy(value)
    return cfg


def _validate_patch(patch: Any, defaults: dict[str, Any],
                    bounds: dict[str, dict[str, tuple[float, float]]],
                    extra: Callable[[str, str, Any], Any] | None
                    = None) -> dict[str, Any]:
    """Validate a tenant config patch against the schema.

    Unknown sections/keys are refused, never silently stored —
    a typo'd fee must not look applied.  ``extra`` handles
    non-numeric leaves (lists, SLA tables, jurisdictions)."""
    if not isinstance(patch, dict) or not patch:
        raise _Refuse("bad_config", detail="patch must be a "
                                           "non-empty object")
    clean: dict[str, Any] = {}
    for section, values in patch.items():
        if section not in defaults or not isinstance(values, dict):
            raise _Refuse("bad_config",
                          detail=f"unknown section {section!r}")
        out: dict[str, Any] = {}
        for key, value in values.items():
            if key not in defaults[section]:
                raise _Refuse("bad_config",
                              detail=f"unknown key {section}.{key}")
            bound = bounds.get(section, {}).get(key)
            if bound is not None:
                if isinstance(value, bool) or \
                        not isinstance(value, (int, float)):
                    raise _Refuse("bad_config",
                                  detail=f"{section}.{key} "
                                         f"must be a number")
                lo, hi = bound
                if not lo <= float(value) <= hi:
                    raise _Refuse("bad_config",
                                  detail=f"{section}.{key} "
                                         f"outside [{lo}, {hi}]",
                                  value=value)
                out[key] = int(value) if float(value).is_integer() \
                    and isinstance(defaults[section][key], int) \
                    else value
            elif extra is not None:
                out[key] = extra(section, key, value)
            else:
                raise _Refuse("bad_config",
                              detail=f"{section}.{key} is not "
                                     f"configurable here")
        clean[section] = out
    return clean


def _justice_extra(section: str, key: str, value: Any) -> Any:
    if (section, key) == ("jail", "restrictions"):
        if not isinstance(value, list) or len(value) > 32 or \
                not all(isinstance(v, str) and v.strip()
                        for v in value):
            raise _Refuse("bad_config",
                          detail="jail.restrictions must be a "
                                 "list of activity names")
        return [v.strip()[:40] for v in value]
    if (section, key) == ("support", "sla_minutes"):
        if not isinstance(value, dict):
            raise _Refuse("bad_config", detail="sla_minutes "
                                               "must be an object")
        out: dict[str, list[int]] = {}
        for prio, pair in value.items():
            if prio not in TICKET_PRIORITIES or \
                    not isinstance(pair, (list, tuple)) or \
                    len(pair) != 2 or \
                    not all(isinstance(v, (int, float))
                            and 1 <= float(v) <= 525600
                            for v in pair) or \
                    float(pair[0]) > float(pair[1]):
                raise _Refuse(
                    "bad_config",
                    detail=f"sla_minutes.{prio} must be "
                           f"[first<=resolution] minutes")
            out[prio] = [int(pair[0]), int(pair[1])]
        return out
    if (section, key) == ("support", "auto_assign"):
        if not isinstance(value, bool):
            raise _Refuse("bad_config",
                          detail="support.auto_assign is boolean")
        return value
    raise _Refuse("bad_config",
                  detail=f"{section}.{key} is not configurable")


# ── buttons (shared with vaults) ─────────────────────────────────

def render_buttons(title: str, body: str,
                   actions: list[dict[str, Any]], *,
                   prefix: str) -> dict[str, Any]:
    """One action model -> WA buttons/list + TG keyboard +
    numbered text + wave-28 interactive spec.

    ``actions``: ``[{id, label, hint?}]``; the wire payload is
    ``<prefix>:<id>`` on every surface, so a tap, a number and
    a typed label all resolve through :func:`parse_button`."""
    acts = [{"id": str(a["id"]), "label": str(a["label"])[:40],
             "hint": str(a.get("hint") or "")[:72]}
            for a in actions[:10]]
    lines = [title]
    if body:
        lines.append(body)
    for i, act in enumerate(acts, 1):
        lines.append(f"{i}. {act['label']}")
    lines.append("Reply with a number, or tap a button.")
    text = "\n".join(lines)
    if len(acts) <= 3:
        whatsapp: dict[str, Any] = {
            "kind": "buttons", "text": text,
            "buttons": [{"id": f"{prefix}:{a['id']}",
                         "title": a["label"][:20]} for a in acts]}
    else:
        whatsapp = {
            "kind": "list", "text": text,
            "button_text": "Open menu",
            "rows": [{"id": f"{prefix}:{a['id']}",
                      "title": a["label"][:24],
                      "description": a["hint"]} for a in acts]}
    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    for act in acts:
        data = f"{prefix}:{act['id']}"
        if len(data.encode()) > 64:   # TG callback budget
            continue
        row.append({"text": act["label"], "callback_data": data})
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    spec = None
    bridge = None
    try:
        from ..social.chat import interactive as ix
        head = title + (f"\n{body}" if body else "")
        if len(acts) <= 3:
            spec = ix.quick_reply_message(head, [
                ix.Action(id=a["id"], label=a["label"],
                          command=f"{prefix}:{a['id']}",
                          description=a["hint"]) for a in acts])
        else:
            spec = ix.single_select_message(head, [{
                "title": title[:24],
                "rows": [ix.Action(
                    id=a["id"], label=a["label"],
                    command=f"{prefix}:{a['id']}",
                    description=a["hint"],
                    kind=ix.ButtonKind.SINGLE_SELECT)
                    for a in acts],
            }], button_text="Open menu")
        bridge = ix.bridge_buttons(spec)
    except Exception:  # noqa: BLE001 - numbered text still rides
        spec = None
        bridge = None
    # JSON-safe spec summary: menus ride inside exactly-once
    # receipts, so no dataclass may leak into a result dict.
    # bind_buttons() rebuilds the live spec for registration.
    interactive = None
    if spec is not None:
        interactive = {
            "form": spec.form, "body": spec.body,
            "actions": [{"id": a.id, "label": a.label,
                         "command": a.command,
                         "kind": a.kind.value,
                         "description": a.description}
                        for a in spec.all_actions()]}
    return {"title": title, "body": body, "text": text,
            "actions": acts, "whatsapp": whatsapp,
            "telegram": {"kind": "inline_keyboard", "text": text,
                         "keyboard": rows},
            "interactive": interactive,
            "bridge_buttons": bridge, "prefix": prefix}


def bind_buttons(menu: dict[str, Any], *, tenant: str,
                 room: str, member: str,
                 platform: str = "whatsapp", registry=None,
                 ttl_s: float = 1800.0,
                 now: float | None = None):
    """Register a rendered menu with the wave-28 bound-button
    registry (tenant/room/member-scoped, expiring, exactly-once
    taps).  Returns the BoundInteractive whose wire ids the
    surface renders; ``None`` when the interactive layer is
    unavailable, in which case numbered text still works."""
    try:
        from ..social.chat import interactive as ix
    except Exception:  # noqa: BLE001
        return None
    acts = menu.get("actions") or []
    prefix = str(menu.get("prefix") or "justice")
    head = str(menu.get("title") or "Menu")
    if menu.get("body"):
        head += f"\n{menu['body']}"
    if len(acts) <= 3:
        spec = ix.quick_reply_message(head, [
            ix.Action(id=a["id"], label=a["label"],
                      command=f"{prefix}:{a['id']}",
                      description=a.get("hint", ""))
            for a in acts])
    else:
        spec = ix.single_select_message(head, [{
            "title": head[:24],
            "rows": [ix.Action(
                id=a["id"], label=a["label"],
                command=f"{prefix}:{a['id']}",
                description=a.get("hint", ""),
                kind=ix.ButtonKind.SINGLE_SELECT) for a in acts],
        }], button_text="Open menu")
    reg = registry if registry is not None else ix.REGISTRY
    return reg.register(spec, tenant=tenant, room=room,
                        member=member, scope="member",
                        platform=platform, ttl_s=ttl_s, now=now)


def parse_button(text: Any, actions: list[dict[str, Any]], *,
                 prefix: str) -> str | None:
    """Resolve a tap/number/label to an action id, or None.

    Accepts the wire payload (``justice:bail:sen-0001``), a
    bound wave-28 wire id tail, a bare number against the live
    menu, or an exact id/label.  Ordinary chat returns None."""
    raw = str(text or "").strip().lstrip("/")
    if not raw:
        return None
    ids = [str(a["id"]) for a in actions]
    if raw.startswith("ix:"):
        from ..social.chat.interactive import (
            resolve_wire_action_id)
        action_id = resolve_wire_action_id(raw)
        return action_id if action_id in ids else None
    if raw.startswith(prefix + ":"):
        action_id = raw[len(prefix) + 1:].strip()
        return action_id if action_id in ids else None
    if raw.isdigit():
        idx = int(raw) - 1
        return ids[idx] if 0 <= idx < len(ids) else None
    low = raw.lower()
    for act in actions:
        if low in (str(act["id"]).lower(),
                   str(act["label"]).lower()):
            return str(act["id"])
    return None


def _a(action_id: str, label: str, hint: str = "") -> dict[str, Any]:
    return {"id": action_id, "label": label, "hint": hint}


JUSTICE_MENUS: dict[str, dict[str, Any]] = {
    "home": {"title": "⚖️ Justice & support", "actions": [
        _a("jail_status", "🔒 My jail status"),
        _a("bail_quote", "💸 Bail quote"),
        _a("appeal", "📜 Appeal"),
        _a("pardon_request", "🕊 Request pardon"),
        _a("council", "🏛 Council roster"),
        _a("decrees", "📣 Decrees"),
        _a("ticket_open", "🎫 Open support ticket"),
        _a("ticket_queue", "🧭 Ticket queue"),
        _a("ledger", "🧾 Sentence ledger"),
    ]},
    "council": {"title": "🏛 Council chamber", "actions": [
        _a("decree_propose", "📣 Propose decree"),
        _a("decrees", "📣 Decrees & votes"),
        _a("sentence", "🔒 Sentence"),
        _a("pardon", "🕊 Pardon"),
        _a("ticket_queue", "🧭 Ticket queue"),
        _a("audit", "🧾 Audit log"),
        _a("home", "⬅ Back"),
    ]},
}


# ── tenant store: receipts + hash-chained audit ──────────────────

class _TenantStore:
    """Per-tenant JSON state with exactly-once receipts and a
    hash-chained, append-only audit ledger.

    Subclasses set ``_filename``, ``_defaults``/``_bounds`` and
    ``_empty()``.  Every mutation runs through :meth:`_run`:
    serialized (thread + file lock), receipt-idempotent, and
    audited exactly once — the audit entry is written by the
    store itself from the operation's declared ``_audit``
    ``(kind, detail)``, so no code path can double-audit or
    forget.  Refusals are audited once too; reads never are.
    """

    _filename = "justice.json"
    _defaults: dict[str, Any] = DEFAULT_JUSTICE_CONFIG
    _bounds = _CONFIG_BOUNDS

    def __init__(self, economy: GroupEconomy | None = None, *,
                 data_dir: Path | str | None = None,
                 economy_dir: Path | str | None = None) -> None:
        self.economy = economy or GroupEconomy(economy_dir)
        self.data_dir = Path(data_dir) if data_dir else _DATA_DIR
        self._lock = threading.RLock()

    def _empty(self) -> dict[str, Any]:
        # Base shape; Justice overrides with its full section map.
        # A real default (not a raise) so the base store is usable
        # and no live path can hit NotImplementedError.
        return {"version": 1, "tenant": "", "config": {},
                "audit": [], "counters": {}}

    def _extra_config(self, section: str, key: str,
                      value: Any) -> Any:
        return _justice_extra(section, key, value)

    def _path(self, tenant: str) -> Path:
        return self.data_dir / safe_group_stem(tenant) / \
            self._filename

    def _load(self, tenant: str) -> dict[str, Any]:
        path = self._path(tenant)
        if not path.exists():
            return self._empty()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise JusticeError(
                f"{self._filename} unreadable for {tenant}: "
                f"{exc}") from exc
        state = self._empty()
        if isinstance(data, dict):
            state.update(data)
        if state.get("tenant") and state["tenant"] != tenant:
            raise JusticeError(
                f"{self._filename} tenant stamp disagrees with "
                f"its location for {tenant}")
        return state

    def _save(self, tenant: str, state: dict[str, Any]) -> None:
        state["tenant"] = tenant
        path = self._path(tenant)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, path)

    def _cfg(self, state: dict[str, Any]) -> dict[str, Any]:
        return _resolve_config(state.get("config") or {},
                               self._defaults)

    @staticmethod
    def _audit(state: dict[str, Any], kind: str, actor: str,
               detail: str, now: float, op_id: str) -> dict[str, Any]:
        audit = state.setdefault("audit", [])
        prev = audit[-1]["hash"] if audit else _GENESIS
        entry = {"seq": len(audit) + 1, "kind": kind,
                 "actor": actor, "detail": str(detail)[:500],
                 "at": now, "op_id": op_id, "prev": prev}
        entry["hash"] = hashlib.sha256(json.dumps(
            entry, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False).encode()).hexdigest()
        audit.append(entry)
        return entry

    def _run(self, tenant: str, op: str, actor: str,
             op_id: str, now: float | None, fingerprint: str,
             fn: Callable[[dict[str, Any], dict[str, Any],
                           float, str], dict[str, Any]]
             ) -> dict[str, Any]:
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        base_op = str(op_id or uuid.uuid4().hex)
        with self._lock:
            lock_path = self._path(tenant).parent / \
                (self._filename + ".lock")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, "a+", encoding="utf-8") as fh:
                if fcntl is not None:
                    fcntl.flock(fh, fcntl.LOCK_EX)
                try:
                    state = self._load(tenant)
                    receipts = state.setdefault("receipts", {})
                    if op_id and op_id in receipts:
                        saved = receipts[op_id]
                        if fingerprint and \
                                saved.get("_fp") not in \
                                ("", fingerprint):
                            return {"ok": False,
                                    "reason": "op_id_conflict",
                                    "op_id": op_id,
                                    "detail": "op_id already "
                                              "used for a "
                                              "different "
                                              "operation"}
                        replay = copy.deepcopy(saved["result"])
                        replay["duplicate"] = True
                        return replay
                    try:
                        result = fn(state, self._cfg(state),
                                    moment, base_op)
                    except _Refuse as refuse:
                        result = {"ok": False,
                                  "reason": refuse.reason,
                                  **refuse.extra,
                                  "_audit": (f"{op}:refused",
                                             refuse.reason)}
                    result.setdefault("ok", True)
                    audit = result.pop("_audit", (op, ""))
                    if audit is None:
                        # empty tick advance: no state transition,
                        # no audit entry — a 15-minute tick must
                        # not grow the hash-chained ledger forever
                        result["audit_seq"] = len(
                            state.get("audit") or [])
                    else:
                        audit_kind, audit_detail = audit
                        entry = self._audit(
                            state, audit_kind, actor,
                            audit_detail, moment, base_op)
                        result["audit_seq"] = entry["seq"]
                    if op_id:
                        receipts[op_id] = {
                            "_fp": fingerprint,
                            "result": copy.deepcopy(result)}
                        while len(receipts) > _RECEIPT_CAP:
                            receipts.pop(next(iter(receipts)))
                    self._save(tenant, state)
                    return result
                finally:
                    if fcntl is not None:
                        fcntl.flock(fh, fcntl.LOCK_UN)

    def _read(self, tenant: str, now: float | None,
              fn: Callable[[dict[str, Any], dict[str, Any],
                            float], dict[str, Any]]
              ) -> dict[str, Any]:
        tenant = tenant_id_of(tenant)
        moment = float(now if now is not None else time.time())
        with self._lock:
            state = self._load(tenant)
            try:
                result = fn(state, self._cfg(state), moment)
            except _Refuse as refuse:
                return {"ok": False, "reason": refuse.reason,
                        **refuse.extra}
            result.setdefault("ok", True)
            return result

    # ── shared operations ────────────────────────────────────
    def config(self, tenant: str) -> dict[str, Any]:
        return self._read(tenant, None, lambda s, c, n: {
            "config": c})

    def configure(self, tenant: str, actor: str, role: str,
                  patch: dict[str, Any], *,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """Group owner/admin config for this department."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_admin(tenant, actor_key, role)
            clean = _validate_patch(patch, self._defaults,
                                    self._bounds,
                                    self._extra_config)
            overrides = state.setdefault("config", {})
            for section, values in clean.items():
                merged = dict(overrides.get(section) or {})
                for key, value in values.items():
                    if isinstance(value, dict) and \
                            isinstance(merged.get(key), dict):
                        deep = dict(merged[key])
                        deep.update(value)
                        merged[key] = deep
                    else:
                        merged[key] = copy.deepcopy(value)
                overrides[section] = merged
            return {"config": self._cfg(state),
                    "_audit": ("configure",
                               f"keys={sorted(clean)}")}
        return self._run(tenant, "configure", actor_key, op_id,
                         now, _fp("configure", actor_key, patch),
                         fn)

    def audit_log(self, tenant: str, actor: str, role: str, *,
                  limit: int = 100,
                  now: float | None = None) -> dict[str, Any]:
        """Admin/council only: the tenant's audit ledger."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment):
            _require_key(actor_key, "actor")
            _require_council_or_admin(state, actor_key, role,
                                      moment, "audit log")
            audit = state.get("audit") or []
            return {"audit": copy.deepcopy(
                audit[-max(1, int(limit)):]),
                "total": len(audit)}
        return self._read(tenant, now, fn)

    def verify_audit(self, tenant: str) -> dict[str, Any]:
        """Recompute the hash chain from genesis.  Any edited,
        reordered or dropped entry breaks verification at the
        first bad sequence number."""
        def fn(state, cfg, moment):
            prev = _GENESIS
            for i, entry in enumerate(state.get("audit") or [], 1):
                body = {k: entry.get(k) for k in
                        ("seq", "kind", "actor", "detail", "at",
                         "op_id", "prev")}
                digest = hashlib.sha256(json.dumps(
                    body, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=False).encode()).hexdigest()
                if entry.get("seq") != i or \
                        entry.get("prev") != prev or \
                        entry.get("hash") != digest:
                    return {"verified": False, "entries": i - 1,
                            "bad_seq": i}
                prev = entry["hash"]
            return {"verified": True,
                    "entries": len(state.get("audit") or []),
                    "head": prev}
        return self._read(tenant, None, fn)

    # ── money legs (canonical ledger only) ───────────────────
    def _pay_treasury(self, tenant: str, payer: str, amount: int,
                      now: float, op: str) -> bool:
        if amount <= 0:
            return True
        return self.economy.contribute_treasury(
            tenant, payer, int(amount), now=now, op_id=op)

    def _grant_treasury(self, tenant: str, recipient: str,
                        amount: int, reason: str, now: float,
                        op: str) -> bool:
        if amount <= 0:
            return True
        return self.economy.treasury_grant(
            tenant, recipient, int(amount), reason, now=now,
            op_id=op)

    def _next_id(self, state: dict[str, Any], kind: str,
                 prefix: str) -> str:
        counters = state.setdefault("counters", {})
        counters[kind] = int(counters.get(kind) or 0) + 1
        return f"{prefix}-{counters[kind]:04d}"


# ── AI ticket triage (deterministic core, injectable brain) ──────

_TRIAGE_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("safety", "safety-desk",
     ("harass", "threat", "abuse", "scam", "stolen", "hack",
      "unsafe", "blackmail", "impersonat")),
    ("billing", "billing-desk",
     ("paid", "payment", "refund", "charge", "money", "sparks",
      "wallet", "balance", "bail", "fine", "fee", "wire",
      "deposit", "withdraw")),
    ("account", "account-desk",
     ("login", "password", "banned", "jailed", "appeal",
      "pardon", "account", "verify", "passport", "visa")),
    ("technical", "tech-desk",
     ("error", "bug", "crash", "broken", "not working",
      "button", "menu", "offline", "stuck", "timeout")),
)
_URGENT = ("urgent", "asap", "emergency", "outage", "down now",
           "lost everything", "right now")
_HIGH = ("cannot", "can't", "blocked", "locked out", "missing",
         "wrong", "failed")


def ai_triage(subject: str, body: str = "", *,
              category: str = "", priority: str = ""
              ) -> dict[str, Any]:
    """Classify a support ticket: category, priority, queue lane,
    confidence and a suggested first reply.

    Deterministic and offline by construction — the injectable
    brain in :class:`Justice` may override it, but the queue
    never depends on a model being reachable.  Explicit
    member-chosen category/priority win over the classifier
    (the member knows their emergency), except a safety signal
    always escalates priority to at least ``high``."""
    text = f"{subject} {body}".lower()
    found_cat, lane, hits = "general", "general-desk", 0
    for cat, team, words in _TRIAGE_RULES:
        n = sum(1 for w in words if w in text)
        if n > hits:
            found_cat, lane, hits = cat, team, n
    if any(w in text for w in _URGENT):
        found_prio = "critical"
    elif found_cat == "safety" or any(w in text for w in _HIGH):
        found_prio = "high"
    elif hits:
        found_prio = "normal"
    else:
        found_prio = "low"
    chosen_cat = category if category in TICKET_CATEGORIES \
        else found_cat
    if chosen_cat != found_cat:
        lane = dict((c, t) for c, t, _ in _TRIAGE_RULES).get(
            chosen_cat, "general-desk")
    chosen_prio = priority if priority in TICKET_PRIORITIES \
        else found_prio
    if found_cat == "safety" and _PRIORITY_WEIGHT[chosen_prio] \
            < _PRIORITY_WEIGHT["high"]:
        chosen_prio = "high"
    confidence = round(min(0.95, 0.45 + 0.15 * hits), 2) \
        if hits else 0.4
    reply = {
        "safety": "We have flagged this to the safety desk. "
                  "Stay in this thread; do not engage further "
                  "with the account you reported.",
        "billing": "We are checking the ledger entry behind "
                   "this. Share the amount and roughly when it "
                   "moved, and we will trace it leg by leg.",
        "account": "We are reviewing your account standing. "
                   "If this is about a sentence, your appeal "
                   "and pardon buttons are on your jail status.",
        "technical": "We have logged the fault with its "
                     "details. Tell us which surface (WhatsApp/"
                     "Telegram) and what you tapped last.",
        "general": "Thanks — your ticket is in the queue and "
                   "a human will pick it up in SLA order.",
    }[chosen_cat]
    return {"category": chosen_cat, "priority": chosen_prio,
            "lane": lane, "confidence": confidence,
            "suggested_reply": reply, "source": "deterministic"}


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower())
            if len(w) > 2}


# ── the justice department ───────────────────────────────────────

class Justice(_TenantStore):
    """Cyber jail + council decrees + support desk, per tenant."""

    _filename = "justice.json"

    def __init__(self, economy: GroupEconomy | None = None, *,
                 data_dir: Path | str | None = None,
                 economy_dir: Path | str | None = None,
                 triage_fn: Callable[..., dict[str, Any]] | None
                 = None) -> None:
        super().__init__(economy, data_dir=data_dir,
                         economy_dir=economy_dir)
        # Injectable brain: triage_fn(subject, body, category=,
        # priority=) -> dict.  Output is clamped to the ticket
        # vocabulary; any failure falls back to ai_triage and
        # the ticket records which source decided.
        self._triage_fn = triage_fn

    def _empty(self) -> dict[str, Any]:
        return {"version": 1, "tenant": "", "config": {},
                "council": {"seats": []}, "cases": {},
                "sentences": {}, "decrees": {}, "tickets": {},
                "receipts": {}, "audit": [], "counters": {}}

    # ── council ──────────────────────────────────────────────
    def appoint_council(self, tenant: str, actor: str,
                        role: str, member: str, *,
                        title: str = "",
                        term_days: float | None = None,
                        now: float | None = None,
                        op_id: str = "") -> dict[str, Any]:
        """Seat a council member.  Only this group's owner/
        admins appoint — the council is the tenant's own."""
        actor_key, target = _member_key(actor), _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_key(target, "council member")
            _require_admin(tenant, actor_key, role)
            seats = _council_seats(state, moment)
            if target in seats:
                raise _Refuse("already_seated", member=target)
            if len(seats) >= int(cfg["council"]["max_seats"]):
                raise _Refuse("council_full",
                              max_seats=cfg["council"]["max_seats"])
            days = float(term_days if term_days is not None
                         else cfg["council"]["term_days"])
            if not 0 < days <= 3650:
                raise _Refuse("bad_term", term_days=days)
            seat = {"member": target,
                    "title": _clean_text(title, 60) or "Councillor",
                    "appointed_by": actor_key,
                    "appointed_at": moment,
                    "term_end": moment + days * 86400,
                    "removed_at": None}
            state["council"]["seats"].append(seat)
            return {"seat": copy.deepcopy(seat),
                    "council_size": len(seats) + 1,
                    "notify": [_notify(
                        target, "arena_council_seat",
                        f"🏛 You have been seated on the council "
                        f"as {seat['title']}.",
                        f"justice:council:{target}:{moment}")],
                    "_audit": ("council_appoint",
                               f"member={target} days={days}")}
        return self._run(tenant, "appoint_council", actor_key,
                         op_id, now,
                         _fp("appoint", actor_key, target, title,
                             term_days), fn)

    def remove_council(self, tenant: str, actor: str, role: str,
                       member: str, *, reason: str = "",
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        actor_key, target = _member_key(actor), _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_key(target, "council member")
            _require_admin(tenant, actor_key, role)
            seat = _council_seats(state, moment).get(target)
            if seat is None:
                raise _Refuse("not_seated", member=target)
            seat["removed_at"] = moment
            seat["removed_by"] = actor_key
            seat["remove_reason"] = _clean_text(reason, 200)
            return {"removed": target,
                    "notify": [_notify(
                        target, "arena_council_removed",
                        "🏛 Your council seat has ended.",
                        f"justice:council_out:{target}:{moment}")],
                    "_audit": ("council_remove",
                               f"member={target}")}
        return self._run(tenant, "remove_council", actor_key,
                         op_id, now,
                         _fp("remove_council", actor_key, target),
                         fn)

    def council_roster(self, tenant: str, *,
                       now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            seats = _council_seats(state, moment)
            return {"council": [copy.deepcopy(s) for s in
                                seats.values()],
                    "size": len(seats),
                    "max_seats": cfg["council"]["max_seats"],
                    "decree_threshold": self._decree_threshold(
                        len(seats))}
        return self._read(tenant, now, fn)

    @staticmethod
    def _decree_threshold(council_size: int) -> int:
        """Council votes needed to enact: a strict majority of
        seated councillors (1 when no council sits — the admin
        bootstrap path, which needs no vote at all)."""
        return council_size // 2 + 1 if council_size else 0

    # ── charges & sentences ──────────────────────────────────
    def file_charge(self, tenant: str, actor: str, role: str,
                    target: str, charge: str, *,
                    evidence: str = "",
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        """Open a case.  Moderators may charge; only council/
        admin may sentence — charging is not convicting."""
        actor_key, target_key = _member_key(actor), \
            _member_key(target)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_key(target_key, "target")
            auth = _require_staff(state, actor_key, role, moment,
                                  "filing a charge")
            if actor_key == target_key:
                raise _Refuse("self_charge")
            if not _clean_text(charge, 200):
                raise _Refuse("bad_charge")
            case_id = self._next_id(state, "case", "case")
            case = {"id": case_id, "target": target_key,
                    "charge": _clean_text(charge, 200),
                    "evidence": _clean_text(evidence, 1000),
                    "filed_by": actor_key, "authority": auth,
                    "status": "open", "filed_at": moment,
                    "sentence_id": None}
            state["cases"][case_id] = case
            return {"case": copy.deepcopy(case),
                    "notify": [_notify(
                        target_key, "arena_charge",
                        f"⚖️ Charge filed against you: "
                        f"{case['charge']} ({case_id}).",
                        f"justice:charge:{case_id}")],
                    "_audit": ("charge",
                               f"case={case_id} "
                               f"target={target_key}")}
        return self._run(tenant, "file_charge", actor_key, op_id,
                         now, _fp("charge", actor_key, target_key,
                                  charge), fn)

    def dismiss_case(self, tenant: str, actor: str, role: str,
                     case_id: str, *, reason: str = "",
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_council_or_admin(state, actor_key, role,
                                      moment, "dismissing a case")
            case = state["cases"].get(case_id)
            if not case or case["status"] != "open":
                raise _Refuse("case_not_open", case=case_id)
            case["status"] = "dismissed"
            case["closed_at"] = moment
            case["close_reason"] = _clean_text(reason, 200)
            return {"case": copy.deepcopy(case),
                    "_audit": ("case_dismiss", f"case={case_id}")}
        return self._run(tenant, "dismiss_case", actor_key, op_id,
                         now, _fp("dismiss", actor_key, case_id), fn)

    def _active_sentence(self, state: dict[str, Any],
                         member: str) -> dict[str, Any] | None:
        for rec in state["sentences"].values():
            if rec["member"] == member and \
                    rec["status"] in ("active", "bailed"):
                return rec
        return None

    def _decree_effects(self, state: dict[str, Any],
                        now: float) -> dict[str, Any]:
        effects: dict[str, Any] = {"bail_discount_pct": 0.0,
                                   "sentence_cap_minutes": None,
                                   "jail_lockdown": False,
                                   "sla_boost_pct": 0.0}
        for decree in state["decrees"].values():
            if decree["status"] != "active" or \
                    float(decree.get("expires_at") or 0) <= now:
                continue
            kind, params = decree["kind"], decree.get("params") \
                or {}
            if kind == "bail_discount":
                effects["bail_discount_pct"] = max(
                    effects["bail_discount_pct"],
                    float(params.get("pct") or 0))
            elif kind == "sentence_cap":
                cap = int(params.get("minutes") or 0)
                if cap and (effects["sentence_cap_minutes"]
                            is None or
                            cap < effects["sentence_cap_minutes"]):
                    effects["sentence_cap_minutes"] = cap
            elif kind == "jail_lockdown":
                effects["jail_lockdown"] = True
            elif kind == "sla_boost":
                effects["sla_boost_pct"] = max(
                    effects["sla_boost_pct"],
                    float(params.get("pct") or 0))
        return effects

    def _cell_for(self, state: dict[str, Any],
                  cfg: dict[str, Any]) -> int:
        capacity = int(cfg["jail"]["cell_capacity"])
        occupancy: dict[int, int] = {}
        for rec in state["sentences"].values():
            if rec["status"] == "active":
                occupancy[int(rec["cell"])] = \
                    occupancy.get(int(rec["cell"]), 0) + 1
        cell = 1
        while occupancy.get(cell, 0) >= capacity:
            cell += 1
        return cell

    @staticmethod
    def _sentence_event(rec: dict[str, Any], kind: str,
                        actor: str, detail: str,
                        now: float) -> None:
        rec.setdefault("events", []).append(
            {"at": now, "kind": kind, "actor": actor,
             "detail": _clean_text(detail, 300)})

    def sentence(self, tenant: str, actor: str, role: str,
                 target: str, minutes: float, *,
                 reason: str = "", fine: int = 0,
                 bail_allowed: bool = True, case_id: str = "",
                 stack: bool = False, target_role: str = "",
                 now: float | None = None,
                 op_id: str = "") -> dict[str, Any]:
        """Impose (or stack) a cyber-jail sentence.

        Council or group admin/owner.  A decree sentence cap
        binds everyone, admins included — council law is law.
        The fine is assessed in the ledger and collected from
        the wallet as far as it reaches; the remainder stays
        outstanding (``pay_fine``) rather than blocking the
        sentence or vanishing."""
        actor_key, target_key = _member_key(actor), \
            _member_key(target)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_key(target_key, "target")
            auth = _require_council_or_admin(
                state, actor_key, role, moment, "sentencing")
            if actor_key == target_key:
                raise _Refuse("self_sentence")
            if normalize_role(target_role) == "group_owner":
                raise _Refuse(
                    "protected_target",
                    detail="the group's owner cannot be "
                           "sentenced in their own room")
            minutes_i = int(minutes)
            cap = int(cfg["jail"]["max_sentence_minutes"])
            decree_cap = self._decree_effects(
                state, moment)["sentence_cap_minutes"]
            if decree_cap is not None:
                cap = min(cap, int(decree_cap))
            if not 1 <= minutes_i <= cap:
                raise _Refuse("bad_minutes", minutes=minutes_i,
                              cap=cap)
            fine_i = int(fine)
            if not 0 <= fine_i <= int(cfg["jail"]["fine_max"]):
                raise _Refuse("bad_fine", fine=fine_i,
                              fine_max=cfg["jail"]["fine_max"])
            case = None
            if case_id:
                case = state["cases"].get(case_id)
                if not case or case["status"] != "open" or \
                        case["target"] != target_key:
                    raise _Refuse("case_not_open", case=case_id)
            existing = self._active_sentence(state, target_key)
            if existing and not stack:
                raise _Refuse("already_jailed",
                              sentence_id=existing["id"],
                              status=existing["status"])
            # collect the fine first (money leg before state):
            # as far as the wallet reaches, rest outstanding.
            collected = 0
            if fine_i:
                balance = max(0, self.economy.balance(
                    tenant, target_key))
                collected = min(balance, fine_i)
                if collected and not self._pay_treasury(
                        tenant, target_key, collected, moment,
                        base_op + ":fine"):
                    collected = 0
            if existing and stack:
                rec = existing
                if rec["status"] == "active":
                    rec["jail_until"] = max(
                        float(rec["jail_until"]), moment) + \
                        minutes_i * 60
                else:  # bailed: custody debt grows
                    rec["remaining_s"] = float(
                        rec.get("remaining_s") or 0) + \
                        minutes_i * 60
                rec["minutes"] = int(rec["minutes"]) + minutes_i
                rec["fine_assessed"] += fine_i
                rec["fine_collected"] += collected
                rec["fine_outstanding"] += fine_i - collected
                self._sentence_event(
                    rec, "stacked", actor_key,
                    f"+{minutes_i}m fine={fine_i} {reason}",
                    moment)
                sentence_id = rec["id"]
            else:
                sentence_id = self._next_id(state, "sentence",
                                            "sen")
                rec = {
                    "id": sentence_id, "member": target_key,
                    "imposed_by": actor_key, "authority": auth,
                    "reason": _clean_text(reason, 300),
                    "case_id": case_id or None,
                    "minutes": minutes_i,
                    "started_at": moment,
                    "jail_until": moment + minutes_i * 60,
                    "remaining_s": None, "status": "active",
                    "cell": self._cell_for(state, cfg),
                    "bail_allowed": bool(bail_allowed),
                    "fine_assessed": fine_i,
                    "fine_collected": collected,
                    "fine_outstanding": fine_i - collected,
                    "fine_waived": 0, "bail": None,
                    "appeal": None, "pardon_request": None,
                    "refund_owed": 0, "refund_to": "",
                    "events": []}
                self._sentence_event(rec, "sentenced", actor_key,
                                     reason, moment)
                state["sentences"][sentence_id] = rec
            if case is not None:
                case["status"] = "sentenced"
                case["sentence_id"] = sentence_id
                case["closed_at"] = moment
            return {"sentence": copy.deepcopy(rec),
                    "menu": self.sentence_menu(rec),
                    "notify": [_notify(
                        target_key, "arena_sentence",
                        f"🔒 Sentenced to {minutes_i} minutes in "
                        f"cyber jail (cell {rec['cell']})"
                        + (f", fine {fine_i}" if fine_i else "")
                        + ". Bail, appeal and pardon are on "
                          "your jail status.",
                        f"justice:sentence:{sentence_id}:"
                        f"{base_op}")],
                    "_audit": ("sentence",
                               f"id={sentence_id} "
                               f"target={target_key} "
                               f"minutes={minutes_i} "
                               f"fine={fine_i} auth={auth}")}
        return self._run(tenant, "sentence", actor_key, op_id,
                         now, _fp("sentence", actor_key, target_key,
                                  minutes, fine, case_id, stack),
                         fn)

    def jail_status(self, tenant: str, member: str, *,
                    now: float | None = None) -> dict[str, Any]:
        key = _member_key(member)

        def fn(state, cfg, moment):
            _require_key(key)
            rec = self._active_sentence(state, key)
            history = [r for r in state["sentences"].values()
                       if r["member"] == key]
            if rec is None:
                return {"member": key, "jailed": False,
                        "sentences_total": len(history),
                        "restrictions": []}
            remaining = self._remaining_s(rec, moment)
            return {"member": key, "jailed": rec["status"]
                    == "active", "status": rec["status"],
                    "sentence": copy.deepcopy(rec),
                    "remaining_s": int(remaining),
                    "restrictions": list(
                        cfg["jail"]["restrictions"])
                    if rec["status"] == "active" else [],
                    "bail_quote": self._bail_quote(
                        state, cfg, rec, moment),
                    "menu": self.sentence_menu(rec)}
        return self._read(tenant, now, fn)

    def is_jailed(self, tenant: str, member: str, *,
                  now: float | None = None) -> bool:
        return bool(self.jail_status(tenant, member,
                                     now=now).get("jailed"))

    def restrictions_for(self, tenant: str, member: str, *,
                         now: float | None = None) -> list[str]:
        """Activities the integrator must refuse while jailed."""
        return list(self.jail_status(tenant, member, now=now)
                    .get("restrictions") or [])

    @staticmethod
    def _remaining_s(rec: dict[str, Any], now: float) -> float:
        if rec["status"] == "active":
            return max(0.0, float(rec["jail_until"]) - now)
        if rec["status"] == "bailed":
            return max(0.0, float(rec.get("remaining_s") or 0))
        return 0.0

    def ledger(self, tenant: str, actor: str, role: str, *,
               member: str = "", limit: int = 50,
               now: float | None = None) -> dict[str, Any]:
        """The sentence ledger.  Members read their own record;
        council/staff read the tenant's whole ledger."""
        actor_key = _member_key(actor)
        member_key = _member_key(member) if member else ""

        def fn(state, cfg, moment):
            _require_key(actor_key, "actor")
            auth = _authority(state, actor_key, role, moment)
            if auth in ("council", "admin", "moderator"):
                scope = member_key
            elif auth == "member":
                if member_key and member_key != actor_key:
                    raise _Refuse(
                        "not_authorized",
                        detail="members read their own ledger")
                scope = actor_key
            else:
                raise _Refuse("not_authorized",
                              authority=auth or "none")
            rows = [copy.deepcopy(r) for r in
                    state["sentences"].values()
                    if not scope or r["member"] == scope]
            rows.sort(key=lambda r: r["started_at"])
            return {"ledger": rows[-max(1, int(limit)):],
                    "total": len(rows), "scope": scope or "all"}
        return self._read(tenant, now, fn)

    # ── bail ─────────────────────────────────────────────────
    def _bail_quote(self, state: dict[str, Any],
                    cfg: dict[str, Any], rec: dict[str, Any],
                    now: float) -> dict[str, Any] | None:
        if rec["status"] != "active" or \
                not rec.get("bail_allowed"):
            return None
        effects = self._decree_effects(state, now)
        remaining_min = math.ceil(
            self._remaining_s(rec, now) / 60)
        priors = sum(1 for r in state["sentences"].values()
                     if r["member"] == rec["member"]
                     and r["id"] != rec["id"])
        multiplier = min(3.0, 1.0 + 0.25 * priors)
        gross = (int(cfg["jail"]["bail_base"]) +
                 int(cfg["jail"]["bail_per_minute"]) *
                 remaining_min) * multiplier
        discount = effects["bail_discount_pct"]
        amount = int(math.ceil(gross * (1 - discount / 100)))
        return {"sentence_id": rec["id"], "amount": amount,
                "remaining_minutes": remaining_min,
                "priors": priors, "multiplier": multiplier,
                "discount_pct": discount,
                "lockdown": effects["jail_lockdown"],
                "fee_pct_on_surrender":
                    cfg["jail"]["bail_fee_pct"],
                "window_hours": cfg["jail"]["bail_window_hours"]}

    def quote_bail(self, tenant: str, sentence_id: str, *,
                   now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            rec = state["sentences"].get(sentence_id)
            if not rec:
                raise _Refuse("unknown_sentence",
                              sentence=sentence_id)
            quote = self._bail_quote(state, cfg, rec, moment)
            if quote is None:
                raise _Refuse("bail_unavailable",
                              status=rec["status"],
                              bail_allowed=rec.get("bail_allowed"))
            return {"quote": quote}
        return self._read(tenant, now, fn)

    def post_bail(self, tenant: str, payer: str, role: str,
                  sentence_id: str, *,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """Post bail (self or for another member).  The amount
        sits in treasury escrow; custody pauses with the
        remaining time frozen until surrender, pardon or the
        bail window lapsing (forfeit + custody resumes)."""
        payer_key = _member_key(payer)

        def fn(state, cfg, moment, base_op):
            _require_key(payer_key, "payer")
            _require_role(role, _MEMBER_ROLES, "posting bail")
            rec = state["sentences"].get(sentence_id)
            if not rec:
                raise _Refuse("unknown_sentence",
                              sentence=sentence_id)
            quote = self._bail_quote(state, cfg, rec, moment)
            if quote is None:
                raise _Refuse("bail_unavailable",
                              status=rec["status"])
            if quote["lockdown"]:
                raise _Refuse(
                    "jail_lockdown",
                    detail="a council lockdown decree suspends "
                           "bail")
            amount = int(quote["amount"])
            if not self._pay_treasury(tenant, payer_key, amount,
                                      moment, base_op + ":bail"):
                raise _Refuse("funds", amount=amount,
                              wallet=self.economy.balance(
                                  tenant, payer_key))
            rec["remaining_s"] = self._remaining_s(rec, moment)
            rec["status"] = "bailed"
            rec["bail"] = {
                "amount": amount, "payer": payer_key,
                "posted_at": moment,
                "deadline": moment + float(
                    cfg["jail"]["bail_window_hours"]) * 3600,
                "escrow": amount, "refunded": 0,
                "forfeited": False}
            self._sentence_event(rec, "bail_posted", payer_key,
                                 f"amount={amount}", moment)
            return {"sentence": copy.deepcopy(rec),
                    "bail": copy.deepcopy(rec["bail"]),
                    "quote": quote,
                    "notify": [_notify(
                        rec["member"], "arena_bail",
                        f"💸 Bail posted ({amount}) — you are "
                        f"out. Surrender before the window "
                        f"closes or bail is forfeited and "
                        f"custody resumes.",
                        f"justice:bail:{sentence_id}:{base_op}")],
                    "_audit": ("bail_post",
                               f"id={sentence_id} "
                               f"payer={payer_key} "
                               f"amount={amount}")}
        return self._run(tenant, "post_bail", payer_key, op_id,
                         now, _fp("bail", payer_key, sentence_id),
                         fn)

    def _refund_bail(self, tenant: str, rec: dict[str, Any],
                     cfg: dict[str, Any], moment: float,
                     base_op: str, *, fee: bool) -> int:
        """Return escrow to the payer; shortfall becomes a
        recorded refund debt, never a vanished claim."""
        bail = rec.get("bail") or {}
        escrow = int(bail.get("escrow") or 0)
        if escrow <= 0 or not bail.get("payer"):
            return 0
        keep = int(escrow * float(cfg["jail"]["bail_fee_pct"])
                   // 100) if fee else 0
        refund = escrow - keep
        bail["escrow"] = 0
        bail["refunded"] = int(bail.get("refunded") or 0) + refund
        bail["fee_kept"] = keep
        if refund and not self._grant_treasury(
                tenant, bail["payer"], refund, "bail refund",
                moment, base_op + ":bail_refund"):
            rec["refund_owed"] = int(rec.get("refund_owed")
                                     or 0) + refund
            rec["refund_to"] = bail["payer"]
        return refund

    def surrender(self, tenant: str, actor: str, role: str,
                  sentence_id: str, *,
                  now: float | None = None,
                  op_id: str = "") -> dict[str, Any]:
        """Return to custody: remaining time resumes, bail is
        refunded minus the surrender fee.  The sentenced member
        surrenders themselves; staff may record a surrender."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            rec = state["sentences"].get(sentence_id)
            if not rec or rec["status"] != "bailed":
                raise _Refuse("not_bailed", sentence=sentence_id)
            if actor_key != rec["member"]:
                _require_staff(state, actor_key, role, moment,
                               "recording a surrender")
            else:
                _require_role(role, _MEMBER_ROLES, "surrender")
            refund = self._refund_bail(tenant, rec, cfg, moment,
                                       base_op, fee=True)
            rec["status"] = "active"
            rec["jail_until"] = moment + float(
                rec.get("remaining_s") or 0)
            rec["remaining_s"] = None
            self._sentence_event(rec, "surrendered", actor_key,
                                 f"refund={refund}", moment)
            return {"sentence": copy.deepcopy(rec),
                    "refund": refund,
                    "refund_owed": rec.get("refund_owed", 0),
                    "_audit": ("surrender",
                               f"id={sentence_id} "
                               f"refund={refund}")}
        return self._run(tenant, "surrender", actor_key, op_id,
                         now, _fp("surrender", actor_key,
                                  sentence_id), fn)

    def claim_refund(self, tenant: str, actor: str, role: str,
                     sentence_id: str, *,
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        """Retry a bail refund the treasury could not cover."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_role(role, _MEMBER_ROLES, "claiming a refund")
            rec = state["sentences"].get(sentence_id)
            if not rec or not int(rec.get("refund_owed") or 0):
                raise _Refuse("no_refund_owed",
                              sentence=sentence_id)
            if actor_key != rec.get("refund_to"):
                _require_staff(state, actor_key, role, moment,
                               "claiming another's refund")
            owed = int(rec["refund_owed"])
            if not self._grant_treasury(
                    tenant, rec["refund_to"], owed, "bail refund",
                    moment, base_op + ":refund_claim"):
                raise _Refuse("treasury_shortfall", owed=owed)
            rec["refund_owed"] = 0
            self._sentence_event(rec, "refund_claimed", actor_key,
                                 f"amount={owed}", moment)
            return {"sentence_id": sentence_id, "refunded": owed,
                    "_audit": ("refund_claim",
                               f"id={sentence_id} amount={owed}")}
        return self._run(tenant, "claim_refund", actor_key, op_id,
                         now, _fp("refund", actor_key, sentence_id),
                         fn)

    def pay_fine(self, tenant: str, payer: str, role: str,
                 sentence_id: str, amount: int | None = None, *,
                 now: float | None = None,
                 op_id: str = "") -> dict[str, Any]:
        payer_key = _member_key(payer)

        def fn(state, cfg, moment, base_op):
            _require_key(payer_key, "payer")
            _require_role(role, _MEMBER_ROLES, "paying a fine")
            rec = state["sentences"].get(sentence_id)
            if not rec:
                raise _Refuse("unknown_sentence",
                              sentence=sentence_id)
            outstanding = int(rec.get("fine_outstanding") or 0)
            pay = outstanding if amount is None else int(amount)
            if outstanding <= 0 or not 1 <= pay <= outstanding:
                raise _Refuse("bad_amount", amount=pay,
                              outstanding=outstanding)
            if not self._pay_treasury(tenant, payer_key, pay,
                                      moment, base_op + ":fine"):
                raise _Refuse("funds", amount=pay,
                              wallet=self.economy.balance(
                                  tenant, payer_key))
            rec["fine_collected"] += pay
            rec["fine_outstanding"] -= pay
            self._sentence_event(rec, "fine_paid", payer_key,
                                 f"amount={pay}", moment)
            return {"sentence": copy.deepcopy(rec), "paid": pay,
                    "_audit": ("fine_pay",
                               f"id={sentence_id} amount={pay}")}
        return self._run(tenant, "pay_fine", payer_key, op_id, now,
                         _fp("fine", payer_key, sentence_id,
                             amount), fn)

    # ── appeal & pardon ──────────────────────────────────────
    def appeal(self, tenant: str, member: str, role: str,
               sentence_id: str, grounds: str, *,
               now: float | None = None,
               op_id: str = "") -> dict[str, Any]:
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "appealing")
            rec = state["sentences"].get(sentence_id)
            if not rec or rec["member"] != member_key:
                raise _Refuse("unknown_sentence",
                              sentence=sentence_id)
            if rec["status"] not in ("active", "bailed"):
                raise _Refuse("sentence_closed",
                              status=rec["status"])
            if rec.get("appeal"):
                raise _Refuse("already_appealed",
                              sentence=sentence_id)
            window = float(cfg["jail"]["appeal_window_hours"]) \
                * 3600
            if moment > float(rec["started_at"]) + window:
                raise _Refuse("appeal_window_closed",
                              sentence=sentence_id)
            if not _clean_text(grounds, 500):
                raise _Refuse("bad_grounds")
            rec["appeal"] = {"grounds": _clean_text(grounds, 500),
                             "filed_at": moment,
                             "status": "pending",
                             "decided_by": None}
            self._sentence_event(rec, "appeal_filed", member_key,
                                 grounds, moment)
            return {"sentence": copy.deepcopy(rec),
                    "notify": [_notify(
                        "group", "arena_appeal",
                        f"📜 Appeal filed on {sentence_id} — "
                        f"council/admin (not the sentencer) "
                        f"decides.",
                        f"justice:appeal:{sentence_id}")],
                    "_audit": ("appeal", f"id={sentence_id}")}
        return self._run(tenant, "appeal", member_key, op_id, now,
                         _fp("appeal", member_key, sentence_id),
                         fn)

    def decide_appeal(self, tenant: str, actor: str, role: str,
                      sentence_id: str, decision: str, *,
                      new_minutes: float | None = None,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        """Uphold / reduce / release.  The sentencer may not
        decide their own sentence's appeal — separation is the
        point of an appeal."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            auth = _require_council_or_admin(
                state, actor_key, role, moment, "deciding appeals")
            rec = state["sentences"].get(sentence_id)
            if not rec or not rec.get("appeal") or \
                    rec["appeal"]["status"] != "pending":
                raise _Refuse("no_pending_appeal",
                              sentence=sentence_id)
            if actor_key == rec["member"]:
                raise _Refuse("self_appeal_decision")
            if actor_key == rec["imposed_by"]:
                raise _Refuse(
                    "sentencer_cannot_decide",
                    detail="another council member or admin "
                           "decides this appeal")
            if decision not in ("uphold", "reduce", "release"):
                raise _Refuse("bad_decision", decision=decision)
            if decision == "reduce":
                remaining_min = self._remaining_s(rec, moment) / 60
                if not 0 <= float(new_minutes or 0) < remaining_min:
                    raise _Refuse(
                        "bad_minutes", new_minutes=new_minutes,
                        remaining_minutes=round(remaining_min, 1))
            rec["appeal"]["status"] = decision
            rec["appeal"]["decided_by"] = actor_key
            rec["appeal"]["decided_at"] = moment
            refund = 0
            if decision == "release":
                refund = self._refund_bail(tenant, rec, cfg,
                                           moment, base_op,
                                           fee=False)
                rec["status"] = "released_appeal"
                rec["jail_until"] = moment
                rec["remaining_s"] = None
            elif decision == "reduce":
                target = float(new_minutes or 0)
                if rec["status"] == "active":
                    rec["jail_until"] = moment + target * 60
                else:
                    rec["remaining_s"] = target * 60
            self._sentence_event(rec, f"appeal_{decision}",
                                 actor_key, f"auth={auth}", moment)
            return {"sentence": copy.deepcopy(rec),
                    "decision": decision, "refund": refund,
                    "notify": [_notify(
                        rec["member"], "arena_appeal_decision",
                        f"📜 Your appeal was decided: {decision}.",
                        f"justice:appeal_decision:{sentence_id}")],
                    "_audit": ("appeal_decide",
                               f"id={sentence_id} "
                               f"decision={decision}")}
        return self._run(tenant, "decide_appeal", actor_key, op_id,
                         now, _fp("appeal_decide", actor_key,
                                  sentence_id, decision,
                                  new_minutes), fn)

    def request_pardon(self, tenant: str, member: str, role: str,
                       sentence_id: str, reason: str = "", *,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES,
                          "requesting a pardon")
            rec = state["sentences"].get(sentence_id)
            if not rec or rec["member"] != member_key or \
                    rec["status"] not in ("active", "bailed"):
                raise _Refuse("unknown_sentence",
                              sentence=sentence_id)
            if (rec.get("pardon_request") or {}).get(
                    "status") == "pending":
                raise _Refuse("pardon_pending",
                              sentence=sentence_id)
            rec["pardon_request"] = {
                "reason": _clean_text(reason, 500),
                "filed_at": moment, "status": "pending"}
            self._sentence_event(rec, "pardon_requested",
                                 member_key, reason, moment)
            return {"sentence": copy.deepcopy(rec),
                    "notify": [_notify(
                        "group", "arena_pardon_request",
                        f"🕊 Pardon requested on {sentence_id}.",
                        f"justice:pardon_req:{sentence_id}:"
                        f"{base_op}")],
                    "_audit": ("pardon_request",
                               f"id={sentence_id}")}
        return self._run(tenant, "request_pardon", member_key,
                         op_id, now,
                         _fp("pardon_req", member_key,
                             sentence_id), fn)

    def pardon(self, tenant: str, actor: str, role: str,
               sentence_id: str, *, waive_fine: bool = True,
               reason: str = "", now: float | None = None,
               op_id: str = "") -> dict[str, Any]:
        """Council/admin pardon: custody ends, bail escrow is
        refunded in full, outstanding fine waived by default.
        Returns integrator effects (clear arena heat/jail)."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            auth = _require_council_or_admin(
                state, actor_key, role, moment, "pardoning")
            rec = state["sentences"].get(sentence_id)
            if not rec or rec["status"] not in ("active",
                                                "bailed"):
                raise _Refuse("unknown_sentence",
                              sentence=sentence_id)
            if actor_key == rec["member"]:
                raise _Refuse("self_pardon")
            refund = self._refund_bail(tenant, rec, cfg, moment,
                                       base_op, fee=False)
            waived = 0
            if waive_fine:
                waived = int(rec.get("fine_outstanding") or 0)
                rec["fine_waived"] = int(rec.get("fine_waived")
                                         or 0) + waived
                rec["fine_outstanding"] = 0
            rec["status"] = "pardoned"
            rec["jail_until"] = moment
            rec["remaining_s"] = None
            if rec.get("pardon_request"):
                rec["pardon_request"]["status"] = "granted"
            self._sentence_event(rec, "pardoned", actor_key,
                                 reason or f"auth={auth}", moment)
            return {"sentence": copy.deepcopy(rec),
                    "refund": refund, "fine_waived": waived,
                    "effects": {"clear_jail": True,
                                "clear_heat": True,
                                "member": rec["member"]},
                    "notify": [_notify(
                        rec["member"], "arena_pardon",
                        "🕊 You have been pardoned — custody, "
                        "heat and jail cleared.",
                        f"justice:pardon:{sentence_id}")],
                    "_audit": ("pardon",
                               f"id={sentence_id} auth={auth} "
                               f"waived={waived}")}
        return self._run(tenant, "pardon", actor_key, op_id, now,
                         _fp("pardon", actor_key, sentence_id,
                             waive_fine), fn)

    def deny_pardon(self, tenant: str, actor: str, role: str,
                    sentence_id: str, *, reason: str = "",
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_council_or_admin(state, actor_key, role,
                                      moment, "denying pardons")
            rec = state["sentences"].get(sentence_id)
            if not rec or (rec.get("pardon_request") or {}).get(
                    "status") != "pending":
                raise _Refuse("no_pending_pardon",
                              sentence=sentence_id)
            if actor_key == rec["member"]:
                raise _Refuse("self_pardon")
            rec["pardon_request"]["status"] = "denied"
            rec["pardon_request"]["decided_by"] = actor_key
            self._sentence_event(rec, "pardon_denied", actor_key,
                                 reason, moment)
            return {"sentence": copy.deepcopy(rec),
                    "notify": [_notify(
                        rec["member"], "arena_pardon_denied",
                        "🕊 Your pardon request was denied.",
                        f"justice:pardon_denied:{sentence_id}:"
                        f"{base_op}")],
                    "_audit": ("pardon_deny",
                               f"id={sentence_id}")}
        return self._run(tenant, "deny_pardon", actor_key, op_id,
                         now, _fp("pardon_deny", actor_key,
                                  sentence_id), fn)

    # ── decrees ──────────────────────────────────────────────
    @staticmethod
    def _validate_decree(kind: str,
                         params: dict[str, Any]) -> dict[str, Any]:
        if kind not in DECREE_KINDS:
            raise _Refuse("unknown_decree", kind=kind,
                          kinds=list(DECREE_KINDS))
        params = params or {}
        if kind in ("bail_discount", "sla_boost"):
            pct = float(params.get("pct") or 0)
            if not 0 < pct <= 90:
                raise _Refuse("bad_params", detail="pct in "
                                                   "(0, 90]")
            return {"pct": pct}
        if kind == "sentence_cap":
            minutes = int(params.get("minutes") or 0)
            if not 1 <= minutes <= 525600:
                raise _Refuse("bad_params",
                              detail="minutes in [1, 525600]")
            return {"minutes": minutes}
        return {}

    def propose_decree(self, tenant: str, actor: str, role: str,
                       kind: str,
                       params: dict[str, Any] | None = None, *,
                       title: str = "", days: float = 7,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        """Propose council law.

        With a council seated, a decree enacts only on a council
        majority vote — an admin proposing does not enact, and
        an admin vote counts only if they also hold a seat.
        With no council seated, a group admin/owner decree
        enacts immediately (bootstrap: the tenant is never
        lawless because it has not seated a council yet)."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            auth = _require_council_or_admin(
                state, actor_key, role, moment, "proposing decrees")
            clean = self._validate_decree(kind, params or {})
            if not 0 < float(days) <= 90:
                raise _Refuse("bad_days", days=days)
            decree_id = self._next_id(state, "decree", "dec")
            council_size = len(_council_seats(state, moment))
            decree = {"id": decree_id, "kind": kind,
                      "params": clean,
                      "title": _clean_text(title, 120) or kind,
                      "proposed_by": actor_key,
                      "authority": auth, "status": "voting",
                      "votes": {}, "repeal_votes": {},
                      "proposed_at": moment,
                      "days": float(days), "enacted_at": None,
                      "expires_at": None}
            state["decrees"][decree_id] = decree
            notify: list[dict[str, Any]] = []
            if council_size == 0:
                notify = self._enact_decree(tenant, state, cfg,
                                            decree, moment,
                                            base_op)
            else:
                notify = [_notify(
                    "group", "arena_decree_proposed",
                    f"📣 Decree proposed: {decree['title']} "
                    f"({kind}) — council votes.",
                    f"justice:decree:{decree_id}")]
            return {"decree": copy.deepcopy(decree),
                    "council_size": council_size,
                    "threshold": self._decree_threshold(
                        council_size),
                    "menu": self.decree_menu(decree),
                    "notify": notify,
                    "_audit": ("decree_propose",
                               f"id={decree_id} kind={kind} "
                               f"status={decree['status']}")}
        return self._run(tenant, "propose_decree", actor_key,
                         op_id, now,
                         _fp("decree", actor_key, kind, params,
                             days), fn)

    def _enact_decree(self, tenant: str, state: dict[str, Any],
                      cfg: dict[str, Any],
                      decree: dict[str, Any], moment: float,
                      base_op: str) -> list[dict[str, Any]]:
        decree["status"] = "active"
        decree["enacted_at"] = moment
        decree["expires_at"] = moment + float(decree["days"]) \
            * 86400
        notify = [_notify(
            "group", "arena_decree",
            f"📣 Decree enacted: {decree['title']} "
            f"({decree['kind']}) for {decree['days']} days.",
            f"justice:decree_enacted:{decree['id']}")]
        if decree["kind"] in ("amnesty", "fine_waiver"):
            for rec in state["sentences"].values():
                if decree["kind"] == "fine_waiver":
                    waived = int(rec.get("fine_outstanding") or 0)
                    if waived:
                        rec["fine_waived"] = int(
                            rec.get("fine_waived") or 0) + waived
                        rec["fine_outstanding"] = 0
                        self._sentence_event(
                            rec, "fine_waived_decree",
                            decree["proposed_by"],
                            f"waived={waived}", moment)
                    continue
                if rec["status"] not in ("active", "bailed"):
                    continue
                self._refund_bail(tenant, rec, cfg, moment,
                                  base_op + ":" + rec["id"],
                                  fee=False)
                waived = int(rec.get("fine_outstanding") or 0)
                rec["fine_waived"] = int(rec.get("fine_waived")
                                         or 0) + waived
                rec["fine_outstanding"] = 0
                rec["status"] = "amnesty"
                rec["jail_until"] = moment
                rec["remaining_s"] = None
                self._sentence_event(rec, "amnesty",
                                     decree["proposed_by"],
                                     decree["id"], moment)
                notify.append(_notify(
                    rec["member"], "arena_amnesty",
                    "🕊 Amnesty decree — you are released, "
                    "fines waived, bail refunded.",
                    f"justice:amnesty:{decree['id']}:{rec['id']}"))
        return notify

    def vote_decree(self, tenant: str, actor: str, role: str,
                    decree_id: str, yes: bool = True, *,
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        """Council vote.  Seats vote, platform roles do not."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            seats = _council_seats(state, moment)
            if actor_key not in seats:
                raise _Refuse(
                    "not_council",
                    detail="only seated council members vote "
                           "on decrees")
            decree = state["decrees"].get(decree_id)
            if not decree or decree["status"] != "voting":
                raise _Refuse("decree_not_voting",
                              decree=decree_id)
            decree["votes"][actor_key] = bool(yes)
            yes_votes = sum(1 for v in decree["votes"].values()
                            if v)
            no_votes = len(decree["votes"]) - yes_votes
            threshold = self._decree_threshold(len(seats))
            notify: list[dict[str, Any]] = []
            if yes_votes >= threshold:
                notify = self._enact_decree(tenant, state, cfg,
                                            decree, moment,
                                            base_op)
            elif no_votes >= threshold:
                decree["status"] = "rejected"
                notify = [_notify(
                    "group", "arena_decree_rejected",
                    f"📣 Decree rejected: {decree['title']}.",
                    f"justice:decree_rejected:{decree_id}")]
            return {"decree": copy.deepcopy(decree),
                    "yes": yes_votes, "no": no_votes,
                    "threshold": threshold, "notify": notify,
                    "_audit": ("decree_vote",
                               f"id={decree_id} yes={yes_votes} "
                               f"no={no_votes} "
                               f"status={decree['status']}")}
        return self._run(tenant, "vote_decree", actor_key, op_id,
                         now, _fp("decree_vote", actor_key,
                                  decree_id, yes), fn)

    def repeal_decree(self, tenant: str, actor: str, role: str,
                      decree_id: str, *,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        """Repeal active law: group admin/owner immediately, or
        a council majority of repeal votes."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            auth = _require_council_or_admin(
                state, actor_key, role, moment, "repealing decrees")
            decree = state["decrees"].get(decree_id)
            if not decree or decree["status"] != "active":
                raise _Refuse("decree_not_active",
                              decree=decree_id)
            seats = _council_seats(state, moment)
            notify: list[dict[str, Any]] = []
            if auth == "admin" or not seats:
                decree["status"] = "repealed"
                decree["repealed_at"] = moment
                decree["repealed_by"] = actor_key
            else:
                decree.setdefault("repeal_votes", {})[actor_key] \
                    = True
                votes = len(decree["repeal_votes"])
                if votes >= self._decree_threshold(len(seats)):
                    decree["status"] = "repealed"
                    decree["repealed_at"] = moment
                    decree["repealed_by"] = actor_key
            if decree["status"] == "repealed":
                notify = [_notify(
                    "group", "arena_decree_repealed",
                    f"📣 Decree repealed: {decree['title']}.",
                    f"justice:decree_repealed:{decree_id}")]
            return {"decree": copy.deepcopy(decree),
                    "notify": notify,
                    "_audit": ("decree_repeal",
                               f"id={decree_id} "
                               f"status={decree['status']}")}
        return self._run(tenant, "repeal_decree", actor_key, op_id,
                         now, _fp("decree_repeal", actor_key,
                                  decree_id), fn)

    def decrees(self, tenant: str, *, active_only: bool = False,
                now: float | None = None) -> dict[str, Any]:
        def fn(state, cfg, moment):
            rows = []
            for decree in state["decrees"].values():
                row = copy.deepcopy(decree)
                if row["status"] == "active" and \
                        float(row.get("expires_at") or 0) <= moment:
                    row["status"] = "expired"
                if active_only and row["status"] != "active":
                    continue
                rows.append(row)
            rows.sort(key=lambda d: d["proposed_at"])
            return {"decrees": rows,
                    "effects": self._decree_effects(state, moment)}
        return self._read(tenant, now, fn)

    # ── support tickets ──────────────────────────────────────
    def _triage(self, subject: str, body: str, category: str,
                priority: str) -> dict[str, Any]:
        if self._triage_fn is not None:
            try:
                raw = self._triage_fn(subject, body,
                                      category=category,
                                      priority=priority) or {}
                cat = raw.get("category")
                prio = raw.get("priority")
                if cat in TICKET_CATEGORIES and \
                        prio in TICKET_PRIORITIES:
                    return {
                        "category": cat, "priority": prio,
                        "lane": _clean_text(raw.get("lane"), 40)
                        or f"{cat}-desk",
                        "confidence": max(0.0, min(1.0, float(
                            raw.get("confidence") or 0.5))),
                        "suggested_reply": _clean_text(
                            raw.get("suggested_reply"), 500),
                        "source": "brain"}
            except Exception:  # noqa: BLE001 - labelled fallback
                pass
            fallback = ai_triage(subject, body, category=category,
                                 priority=priority)
            fallback["source"] = "deterministic_fallback"
            return fallback
        return ai_triage(subject, body, category=category,
                         priority=priority)

    def open_ticket(self, tenant: str, member: str, role: str,
                    subject: str, body: str = "", *,
                    category: str = "", priority: str = "",
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        """Open a support ticket into the AI-triaged queue.

        Triage assigns category/priority/lane and a suggested
        reply; a near-duplicate of the member's own open ticket
        merges into it instead of forking the queue.  SLA
        deadlines start now (a ``sla_boost`` decree shortens
        them); auto-assignment picks the lane queue."""
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "opening tickets")
            subject_c = _clean_text(subject, 160)
            if not subject_c:
                raise _Refuse("bad_subject")
            body_c = _clean_text(body, 2000)
            triage = self._triage(subject_c, body_c, category,
                                  priority)
            mine = _tokens(subject_c + " " + body_c)
            for existing in state["tickets"].values():
                if existing["member"] != member_key or \
                        existing["status"] not in (
                            "open", "in_progress", "reopened"):
                    continue
                theirs = _tokens(existing["subject"] + " " +
                                 existing["body"])
                union = mine | theirs
                similarity = len(mine & theirs) / len(union) \
                    if union else 0.0
                if similarity >= 0.6:
                    existing.setdefault("thread", []).append({
                        "at": moment, "by": member_key,
                        "kind": "duplicate_merged",
                        "text": subject_c})
                    return {"ticket": copy.deepcopy(existing),
                            "duplicate_detected": True,
                            "similarity": round(similarity, 2),
                            "_audit": ("ticket_duplicate",
                                       f"id={existing['id']}")}
            first_min, resolve_min = cfg["support"][
                "sla_minutes"][triage["priority"]]
            boost = self._decree_effects(state, moment)[
                "sla_boost_pct"]
            factor = 1 - boost / 100
            ticket_id = self._next_id(state, "ticket", "tkt")
            ticket = {
                "id": ticket_id, "member": member_key,
                "subject": subject_c, "body": body_c,
                "category": triage["category"],
                "priority": triage["priority"],
                "lane": triage["lane"],
                "triage": triage, "status": "open",
                "assignee": triage["lane"] if cfg["support"]
                ["auto_assign"] else None,
                "opened_at": moment, "first_response_at": None,
                "resolved_at": None, "closed_at": None,
                "resolution": "", "reopen_count": 0,
                "escalations": 0, "csat": None,
                "sla": {
                    "first_due": moment + first_min * 60 * factor,
                    "resolve_due": moment + resolve_min * 60
                    * factor,
                    "first_warned": False, "first_breached": False,
                    "resolve_warned": False,
                    "resolve_breached": False,
                    "credit_paid": 0, "credit_owed": 0},
                "thread": [{"at": moment, "by": member_key,
                            "kind": "opened", "text": body_c}]}
            state["tickets"][ticket_id] = ticket
            return {"ticket": copy.deepcopy(ticket),
                    "duplicate_detected": False,
                    "suggested_reply":
                        triage["suggested_reply"],
                    "menu": self.ticket_menu(ticket),
                    "notify": [_notify(
                        "group", "arena_ticket",
                        f"🎫 {ticket_id} [{triage['priority']}/"
                        f"{triage['category']}] {subject_c} → "
                        f"{triage['lane']}",
                        f"justice:ticket:{ticket_id}")],
                    "_audit": ("ticket_open",
                               f"id={ticket_id} "
                               f"prio={triage['priority']} "
                               f"cat={triage['category']} "
                               f"src={triage['source']}")}
        return self._run(tenant, "open_ticket", member_key, op_id,
                         now, _fp("ticket", member_key, subject,
                                  body, category, priority), fn)

    @staticmethod
    def _queue_score(ticket: dict[str, Any], now: float) -> float:
        """Priority first, then SLA risk, then age — the queue
        a human should actually work, not FIFO."""
        score = _PRIORITY_WEIGHT.get(ticket["priority"], 100)
        sla = ticket["sla"]
        if ticket["first_response_at"] is None:
            span = max(1.0, sla["first_due"] -
                       ticket["opened_at"])
            score += 100 * min(1.5, max(0.0, (now -
                                               ticket["opened_at"])
                                        / span))
        span = max(1.0, sla["resolve_due"] - ticket["opened_at"])
        score += 100 * min(1.5, max(0.0, (now -
                                           ticket["opened_at"])
                                    / span))
        score += min(50.0, (now - ticket["opened_at"]) / 3600)
        return round(score, 2)

    def ticket_queue(self, tenant: str, actor: str, role: str, *,
                     lane: str = "", limit: int = 50,
                     now: float | None = None) -> dict[str, Any]:
        """Staff queue in work order.  Members use my_tickets."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment):
            _require_key(actor_key, "actor")
            _require_staff(state, actor_key, role, moment,
                           "the ticket queue")
            rows = [t for t in state["tickets"].values()
                    if t["status"] in ("open", "in_progress",
                                       "reopened")
                    and (not lane or t["lane"] == lane)]
            rows.sort(key=lambda t: -self._queue_score(t, moment))
            out = []
            for ticket in rows[:max(1, int(limit))]:
                row = copy.deepcopy(ticket)
                row["queue_score"] = self._queue_score(ticket,
                                                       moment)
                out.append(row)
            return {"queue": out, "open_total": len(rows)}
        return self._read(tenant, now, fn)

    def my_tickets(self, tenant: str, member: str, *,
                   now: float | None = None) -> dict[str, Any]:
        key = _member_key(member)

        def fn(state, cfg, moment):
            _require_key(key)
            rows = [copy.deepcopy(t) for t in
                    state["tickets"].values()
                    if t["member"] == key]
            rows.sort(key=lambda t: t["opened_at"])
            return {"tickets": rows}
        return self._read(tenant, now, fn)

    def _ticket(self, state: dict[str, Any],
                ticket_id: str) -> dict[str, Any]:
        ticket = state["tickets"].get(ticket_id)
        if not ticket:
            raise _Refuse("unknown_ticket", ticket=ticket_id)
        return ticket

    def assign_ticket(self, tenant: str, actor: str, role: str,
                      ticket_id: str, assignee: str, *,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        actor_key = _member_key(actor)
        assignee_key = _member_key(assignee) or \
            _clean_text(assignee, 40)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_staff(state, actor_key, role, moment,
                           "assigning tickets")
            ticket = self._ticket(state, ticket_id)
            if ticket["status"] in ("resolved", "closed"):
                raise _Refuse("ticket_closed", ticket=ticket_id)
            if not assignee_key:
                raise _Refuse("bad_assignee")
            ticket["assignee"] = assignee_key
            ticket["status"] = "in_progress"
            if ticket["first_response_at"] is None:
                ticket["first_response_at"] = moment
            ticket["thread"].append(
                {"at": moment, "by": actor_key, "kind": "assigned",
                 "text": assignee_key})
            return {"ticket": copy.deepcopy(ticket),
                    "notify": [_notify(
                        ticket["member"], "arena_ticket_assigned",
                        f"🎫 {ticket_id} is now with "
                        f"{assignee_key}.",
                        f"justice:ticket_assign:{ticket_id}:"
                        f"{base_op}")],
                    "_audit": ("ticket_assign",
                               f"id={ticket_id} "
                               f"to={assignee_key}")}
        return self._run(tenant, "assign_ticket", actor_key, op_id,
                         now, _fp("assign", actor_key, ticket_id,
                                  assignee_key), fn)

    def reply_ticket(self, tenant: str, actor: str, role: str,
                     ticket_id: str, text: str, *,
                     now: float | None = None,
                     op_id: str = "") -> dict[str, Any]:
        """Owner or staff reply.  A staff reply is a first
        response for SLA purposes; the other side is notified."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            ticket = self._ticket(state, ticket_id)
            is_owner = actor_key == ticket["member"]
            auth = _authority(state, actor_key, role, moment)
            if is_owner:
                _require_role(role, _MEMBER_ROLES,
                              "replying to tickets")
            elif auth not in ("council", "admin", "moderator"):
                raise _Refuse(
                    "not_authorized",
                    detail="only the ticket owner or staff "
                           "reply; other members' tickets are "
                           "private")
            if ticket["status"] == "closed":
                raise _Refuse("ticket_closed", ticket=ticket_id)
            body = _clean_text(text, 2000)
            if not body:
                raise _Refuse("bad_reply")
            ticket["thread"].append(
                {"at": moment, "by": actor_key,
                 "kind": "owner_reply" if is_owner
                 else "staff_reply", "text": body})
            if not is_owner:
                if ticket["first_response_at"] is None:
                    ticket["first_response_at"] = moment
                if ticket["status"] == "open":
                    ticket["status"] = "in_progress"
            target = "group" if is_owner else ticket["member"]
            return {"ticket": copy.deepcopy(ticket),
                    "notify": [_notify(
                        target, "arena_ticket_reply",
                        f"🎫 Reply on {ticket_id}: {body[:200]}",
                        f"justice:ticket_reply:{ticket_id}:"
                        f"{base_op}")],
                    "_audit": ("ticket_reply",
                               f"id={ticket_id} "
                               f"owner={is_owner}")}
        return self._run(tenant, "reply_ticket", actor_key, op_id,
                         now, _fp("reply", actor_key, ticket_id,
                                  text), fn)

    def resolve_ticket(self, tenant: str, actor: str, role: str,
                       ticket_id: str, resolution: str, *,
                       now: float | None = None,
                       op_id: str = "") -> dict[str, Any]:
        """Resolve + auto-notify the member with CSAT buttons.
        The notification intent is part of the receipt, so a
        retry can never notify twice."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            _require_staff(state, actor_key, role, moment,
                           "resolving tickets")
            ticket = self._ticket(state, ticket_id)
            if ticket["status"] in ("resolved", "closed"):
                raise _Refuse("ticket_closed", ticket=ticket_id,
                              status=ticket["status"])
            if not _clean_text(resolution, 1000):
                raise _Refuse("bad_resolution")
            ticket["status"] = "resolved"
            ticket["resolved_at"] = moment
            ticket["resolution"] = _clean_text(resolution, 1000)
            if ticket["first_response_at"] is None:
                ticket["first_response_at"] = moment
            ticket["thread"].append(
                {"at": moment, "by": actor_key, "kind": "resolved",
                 "text": ticket["resolution"]})
            sla = ticket["sla"]
            within = moment <= float(sla["resolve_due"])
            return {"ticket": copy.deepcopy(ticket),
                    "within_sla": within,
                    "menu": self.ticket_menu(ticket),
                    "notify": [_notify(
                        ticket["member"], "arena_ticket_resolved",
                        f"✅ {ticket_id} resolved: "
                        f"{ticket['resolution'][:300]} "
                        f"Reply to reopen, or rate us 1-5.",
                        f"justice:ticket_resolved:{ticket_id}:"
                        f"{ticket['reopen_count']}")],
                    "_audit": ("ticket_resolve",
                               f"id={ticket_id} "
                               f"within_sla={within}")}
        return self._run(tenant, "resolve_ticket", actor_key,
                         op_id, now,
                         _fp("resolve", actor_key, ticket_id,
                             resolution), fn)

    def reopen_ticket(self, tenant: str, member: str, role: str,
                      ticket_id: str, reason: str = "", *,
                      now: float | None = None,
                      op_id: str = "") -> dict[str, Any]:
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "reopening tickets")
            ticket = self._ticket(state, ticket_id)
            if ticket["member"] != member_key:
                raise _Refuse("not_ticket_owner",
                              ticket=ticket_id)
            if ticket["status"] != "resolved":
                raise _Refuse("ticket_not_resolved",
                              status=ticket["status"])
            window = float(cfg["support"]["reopen_window_hours"]) \
                * 3600
            if moment > float(ticket["resolved_at"]) + window:
                raise _Refuse("reopen_window_closed",
                              ticket=ticket_id)
            first_min, resolve_min = cfg["support"][
                "sla_minutes"][ticket["priority"]]
            ticket["status"] = "reopened"
            ticket["reopen_count"] += 1
            ticket["resolved_at"] = None
            ticket["csat"] = None
            ticket["sla"].update({
                "first_due": moment + first_min * 60,
                "resolve_due": moment + resolve_min * 60,
                "first_warned": False, "first_breached": False,
                "resolve_warned": False,
                "resolve_breached": False})
            ticket["first_response_at"] = None
            ticket["thread"].append(
                {"at": moment, "by": member_key, "kind": "reopened",
                 "text": _clean_text(reason, 500)})
            return {"ticket": copy.deepcopy(ticket),
                    "notify": [_notify(
                        "group", "arena_ticket_reopened",
                        f"🎫 {ticket_id} reopened by its owner.",
                        f"justice:ticket_reopen:{ticket_id}:"
                        f"{ticket['reopen_count']}")],
                    "_audit": ("ticket_reopen", f"id={ticket_id}")}
        return self._run(tenant, "reopen_ticket", member_key,
                         op_id, now,
                         _fp("reopen", member_key, ticket_id), fn)

    def escalate_ticket(self, tenant: str, actor: str, role: str,
                        ticket_id: str, reason: str = "", *,
                        now: float | None = None,
                        op_id: str = "") -> dict[str, Any]:
        """Staff anytime; the owner once an SLA is breached or
        the first response is overdue."""
        actor_key = _member_key(actor)

        def fn(state, cfg, moment, base_op):
            _require_key(actor_key, "actor")
            ticket = self._ticket(state, ticket_id)
            if ticket["status"] in ("resolved", "closed"):
                raise _Refuse("ticket_closed", ticket=ticket_id)
            auth = _authority(state, actor_key, role, moment)
            is_owner = actor_key == ticket["member"]
            overdue = ticket["first_response_at"] is None and \
                moment > float(ticket["sla"]["first_due"])
            breached = ticket["sla"]["first_breached"] or \
                ticket["sla"]["resolve_breached"]
            if auth not in ("council", "admin", "moderator") \
                    and not (is_owner and (overdue or breached)):
                raise _Refuse(
                    "not_authorized",
                    detail="owners escalate once an SLA is "
                           "overdue; staff escalate anytime")
            order = list(reversed(TICKET_PRIORITIES))
            idx = order.index(ticket["priority"])
            ticket["priority"] = order[min(idx + 1,
                                           len(order) - 1)]
            ticket["escalations"] += 1
            ticket["thread"].append(
                {"at": moment, "by": actor_key,
                 "kind": "escalated",
                 "text": _clean_text(reason, 300)})
            return {"ticket": copy.deepcopy(ticket),
                    "notify": [_notify(
                        "group", "arena_ticket_escalated",
                        f"🚨 {ticket_id} escalated to "
                        f"{ticket['priority']}.",
                        f"justice:ticket_escalate:{ticket_id}:"
                        f"{ticket['escalations']}")],
                    "_audit": ("ticket_escalate",
                               f"id={ticket_id} "
                               f"prio={ticket['priority']}")}
        return self._run(tenant, "escalate_ticket", actor_key,
                         op_id, now,
                         _fp("escalate", actor_key, ticket_id), fn)

    def rate_ticket(self, tenant: str, member: str, role: str,
                    ticket_id: str, stars: int, *,
                    now: float | None = None,
                    op_id: str = "") -> dict[str, Any]:
        member_key = _member_key(member)

        def fn(state, cfg, moment, base_op):
            _require_key(member_key)
            _require_role(role, _MEMBER_ROLES, "rating tickets")
            ticket = self._ticket(state, ticket_id)
            if ticket["member"] != member_key:
                raise _Refuse("not_ticket_owner",
                              ticket=ticket_id)
            if ticket["status"] not in ("resolved", "closed"):
                raise _Refuse("ticket_not_resolved",
                              status=ticket["status"])
            if not 1 <= int(stars) <= 5:
                raise _Refuse("bad_stars", stars=stars)
            ticket["csat"] = int(stars)
            ticket["status"] = "closed"
            ticket["closed_at"] = moment
            return {"ticket": copy.deepcopy(ticket),
                    "_audit": ("ticket_rate",
                               f"id={ticket_id} stars={stars}")}
        return self._run(tenant, "rate_ticket", member_key, op_id,
                         now, _fp("rate", member_key, ticket_id,
                                  stars), fn)

    def sla_report(self, tenant: str, actor: str, role: str, *,
                   now: float | None = None) -> dict[str, Any]:
        actor_key = _member_key(actor)

        def fn(state, cfg, moment):
            _require_key(actor_key, "actor")
            _require_staff(state, actor_key, role, moment,
                           "the SLA report")
            tickets = list(state["tickets"].values())
            resolved = [t for t in tickets
                        if t["resolved_at"] or
                        t["status"] == "closed"]
            durations = [float(t["resolved_at"]) -
                         float(t["opened_at"]) for t in tickets
                         if t["resolved_at"]]
            first = [float(t["first_response_at"]) -
                     float(t["opened_at"]) for t in tickets
                     if t["first_response_at"]]
            breaches = sum(1 for t in tickets
                           if t["sla"]["resolve_breached"])
            csat = [t["csat"] for t in tickets if t["csat"]]
            return {
                "tickets_total": len(tickets),
                "open": sum(1 for t in tickets if t["status"] in
                            ("open", "in_progress", "reopened")),
                "resolved": len(resolved),
                "resolve_breaches": breaches,
                "breach_rate": round(breaches / len(tickets), 3)
                if tickets else 0.0,
                "avg_first_response_s": round(
                    sum(first) / len(first), 1) if first else None,
                "avg_resolution_s": round(
                    sum(durations) / len(durations), 1)
                if durations else None,
                "csat_avg": round(sum(csat) / len(csat), 2)
                if csat else None,
                "credits_paid": sum(t["sla"]["credit_paid"]
                                    for t in tickets),
                "credits_owed": sum(t["sla"]["credit_owed"]
                                    for t in tickets)}
        return self._read(tenant, now, fn)

    # ── tick ─────────────────────────────────────────────────
    def advance(self, tenant: str, *, now: float | None = None,
                op_id: str = "") -> dict[str, Any]:
        """One justice tick: sentence expiry, bail forfeit,
        decree expiry, ticket SLA warn/breach/escalate/credit
        and resolved-ticket auto-close.

        Every transition is status/flag-guarded, so a second
        tick (any op_id) re-notifies nothing; the tick itself
        is receipt-idempotent and audited exactly once."""
        def fn(state, cfg, moment, base_op):
            events: list[dict[str, Any]] = []
            notify: list[dict[str, Any]] = []
            for rec in state["sentences"].values():
                if rec["status"] == "active" and \
                        float(rec["jail_until"]) <= moment:
                    rec["status"] = "served"
                    self._sentence_event(rec, "served", "",
                                         "", moment)
                    events.append({"kind": "sentence_served",
                                   "id": rec["id"]})
                    notify.append(_notify(
                        rec["member"], "arena_released",
                        "🔓 Sentence served — you are free.",
                        f"justice:served:{rec['id']}"))
                elif rec["status"] == "bailed" and \
                        float((rec.get("bail") or {}).get(
                            "deadline") or 0) <= moment:
                    bail = rec["bail"]
                    bail["forfeited"] = True
                    bail["escrow"] = 0
                    rec["status"] = "active"
                    rec["jail_until"] = moment + float(
                        rec.get("remaining_s") or 0)
                    rec["remaining_s"] = None
                    self._sentence_event(rec, "bail_forfeited",
                                         "", "", moment)
                    events.append({"kind": "bail_forfeited",
                                   "id": rec["id"]})
                    notify.append(_notify(
                        rec["member"], "arena_bail_forfeited",
                        "💸 Bail window lapsed — bail forfeited, "
                        "custody resumed.",
                        f"justice:bail_forfeit:{rec['id']}"))
            for decree in state["decrees"].values():
                if decree["status"] == "active" and \
                        float(decree.get("expires_at") or 0) \
                        <= moment:
                    decree["status"] = "expired"
                    events.append({"kind": "decree_expired",
                                   "id": decree["id"]})
                    notify.append(_notify(
                        "group", "arena_decree_expired",
                        f"📣 Decree expired: {decree['title']}.",
                        f"justice:decree_expired:{decree['id']}"))
            for ticket in state["tickets"].values():
                self._advance_ticket(tenant, cfg, ticket, moment,
                                     base_op, events, notify)
            return {"events": events, "notify": notify,
                    "_audit": ("advance",
                               f"events={len(events)}")
                    if events else None}
        # fingerprint excludes `now`: the op id IS the tick
        # identity, a duplicate firing at a later clock replays
        # the receipt instead of conflicting with it
        return self._run(tenant, "advance", "", op_id, now,
                         _fp("advance"), fn)

    def _advance_ticket(self, tenant: str, cfg: dict[str, Any],
                        ticket: dict[str, Any], moment: float,
                        base_op: str, events: list,
                        notify: list) -> None:
        sla = ticket["sla"]
        if ticket["status"] == "resolved":
            window = float(cfg["support"]["reopen_window_hours"]) \
                * 3600
            if moment > float(ticket["resolved_at"]) + window:
                ticket["status"] = "closed"
                ticket["closed_at"] = moment
                events.append({"kind": "ticket_auto_closed",
                               "id": ticket["id"]})
                notify.append(_notify(
                    ticket["member"], "arena_ticket_closed",
                    f"🎫 {ticket['id']} closed. Open a new "
                    f"ticket anytime.",
                    f"justice:ticket_closed:{ticket['id']}:"
                    f"{ticket['reopen_count']}"))
            return
        if ticket["status"] not in ("open", "in_progress",
                                    "reopened"):
            return
        opened = float(ticket["opened_at"])
        for label, due_key, done in (
                ("first", "first_due",
                 ticket["first_response_at"] is not None),
                ("resolve", "resolve_due", False)):
            due = float(sla[due_key])
            warn_at = opened + 0.75 * (due - opened)
            if not done and not sla[f"{label}_warned"] and \
                    warn_at <= moment < due:
                sla[f"{label}_warned"] = True
                events.append({"kind": f"sla_{label}_warning",
                               "id": ticket["id"]})
                notify.append(_notify(
                    "group", "arena_sla_warning",
                    f"⏰ {ticket['id']} {label}-response SLA "
                    f"at 75%.",
                    f"justice:sla_warn:{ticket['id']}:{label}:"
                    f"{ticket['reopen_count']}"))
            if not done and not sla[f"{label}_breached"] and \
                    moment >= due:
                sla[f"{label}_breached"] = True
                order = list(reversed(TICKET_PRIORITIES))
                idx = order.index(ticket["priority"])
                ticket["priority"] = order[min(idx + 1,
                                               len(order) - 1)]
                ticket["escalations"] += 1
                events.append({"kind": f"sla_{label}_breach",
                               "id": ticket["id"]})
                notify.append(_notify(
                    "group", "arena_sla_breach",
                    f"🚨 {ticket['id']} breached its {label} "
                    f"SLA — auto-escalated to "
                    f"{ticket['priority']}.",
                    f"justice:sla_breach:{ticket['id']}:{label}:"
                    f"{ticket['reopen_count']}"))
                notify.append(_notify(
                    ticket["member"], "arena_sla_breach_member",
                    f"🎫 Sorry — {ticket['id']} missed its "
                    f"{label} SLA and was escalated.",
                    f"justice:sla_breach_member:{ticket['id']}:"
                    f"{label}:{ticket['reopen_count']}"))
                credit = int(cfg["support"]["sla_credit"])
                if credit and label == "resolve":
                    if self._grant_treasury(
                            tenant, ticket["member"], credit,
                            "SLA credit", moment,
                            base_op + f":sla:{ticket['id']}"):
                        sla["credit_paid"] += credit
                    else:
                        sla["credit_owed"] += credit

    # ── menus / buttons ──────────────────────────────────────
    def menu(self, menu_id: str = "home") -> dict[str, Any]:
        spec = JUSTICE_MENUS.get(menu_id) or JUSTICE_MENUS["home"]
        return render_buttons(spec["title"], "",
                              list(spec["actions"]),
                              prefix="justice")

    def sentence_menu(self, rec: dict[str, Any]) -> dict[str, Any]:
        sid = rec["id"]
        actions = []
        if rec["status"] == "active" and rec.get("bail_allowed"):
            actions.append(_a(f"bail:{sid}", "💸 Post bail"))
        if rec["status"] == "bailed":
            actions.append(_a(f"surrender:{sid}", "🔒 Surrender"))
        if rec["status"] in ("active", "bailed"):
            actions.append(_a(f"appeal:{sid}", "📜 Appeal"))
            actions.append(_a(f"pardon_request:{sid}",
                              "🕊 Request pardon"))
        if int(rec.get("fine_outstanding") or 0):
            actions.append(_a(f"pay_fine:{sid}", "🧾 Pay fine"))
        actions.append(_a("ledger", "🧾 My ledger"))
        return render_buttons(
            f"🔒 Sentence {sid}",
            f"Status {rec['status']}, cell {rec['cell']}, "
            f"fine outstanding {rec.get('fine_outstanding', 0)}",
            actions, prefix="justice")

    def decree_menu(self, decree: dict[str, Any]) -> dict[str, Any]:
        did = decree["id"]
        actions = []
        if decree["status"] == "voting":
            actions = [_a(f"decree_yes:{did}", "✅ Vote yes"),
                       _a(f"decree_no:{did}", "❌ Vote no")]
        elif decree["status"] == "active":
            actions = [_a(f"decree_repeal:{did}", "↩ Repeal")]
        actions.append(_a("decrees", "📣 All decrees"))
        return render_buttons(f"📣 {decree['title']}",
                              f"{decree['kind']} — "
                              f"{decree['status']}",
                              actions, prefix="justice")

    def ticket_menu(self, ticket: dict[str, Any]) -> dict[str, Any]:
        tid = ticket["id"]
        if ticket["status"] == "resolved":
            actions = [_a(f"rate:{tid}:5", "⭐⭐⭐⭐⭐"),
                       _a(f"rate:{tid}:3", "⭐⭐⭐"),
                       _a(f"reopen:{tid}", "↩ Reopen")]
        elif ticket["status"] == "closed":
            actions = [_a("ticket_open", "🎫 New ticket")]
        else:
            actions = [_a(f"reply:{tid}", "💬 Reply"),
                       _a(f"escalate:{tid}", "🚨 Escalate"),
                       _a("ticket_queue", "🧭 Queue")]
        return render_buttons(
            f"🎫 {tid} [{ticket['priority']}]",
            ticket["subject"], actions, prefix="justice")

    @staticmethod
    def parse_menu_reply(text: Any, menu: dict[str, Any]
                         ) -> str | None:
        return parse_button(text, menu.get("actions") or [],
                            prefix="justice")
