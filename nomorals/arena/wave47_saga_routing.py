"""Arena saga routing: command / control / parity / buttons / tick.

Wave 47 (builder A).  Wave 46 built the saga department and named
the integrator seam: route ``arena_saga*`` to ``dispatch_saga`` and
surface its ``notify`` exactly once.  The shared registries that
own that last mile (``social.chat.control``, ``wa_routes``,
``arena.binding``, ``arena.commands``, the partner runtime) are
edited by the integrator, not by this department — colliding with
every other builder helps nobody.  So, exactly as wave 27 did for
the 61 core intents, this module is the complete saga-owned
routing surface the integrator plugs in with one route per seam:

* **Command** — :func:`catalog_entries` (the 5 intents in the
  ``commands.catalog_entries`` shape), :func:`resolve_saga_command`
  / :func:`parse_saga_text` (``/arena_saga_choose 1``,
  ``/arena saga choose 1``, ``/arena saga_choose 1``,
  ``/arena_saga_choose@Bot 1``), :func:`classify_saga_verb` for
  the ``/arena <verb>`` namespace, and
  :func:`dispatch_saga_command` returning the
  ``commands.dispatch`` shape ``{ok, command, verb, result,
  reply, notify}`` with the button renders flattened into
  ``result`` (``whatsapp`` / ``telegram`` / ``numbered`` /
  ``actions``) where ``binding._menu_render`` already looks.
* **Control** — :func:`control_entries`: primaries, control arity
  ``(0, None)`` (dispatch owns usage, the arena law), help
  ``what/usage/example/related``, list-group and short-title
  rows, ready to drop into the control catalog tables.
* **Parity** — :func:`saga_parity_cells` (kind x surface, the
  ``wa_routes`` cell shape, no live-proof claims: buttons are
  ``degraded`` until a real tap is probed, numbered text always
  rides) and :func:`saga_wa_route` (the ``arena_wa_route`` shape).
* **Buttons** — every saga reply carries the one menu model
  rendered for WhatsApp (buttons/list), Telegram (inline
  keyboard, 64-byte callback budget) and numbered text, and
  opening it records a tenant+member menu session in the saga
  slice (``state["saga"]["menu_sessions"]``, 1800s TTL like the
  core menu) bound to the saga/chapter it was minted for.
  :func:`handle_saga_menu_text` resolves taps
  (``arena:saga_choose_1``, bound ``ix:<token>:saga_choose_1``),
  bare numbers and exact labels against that session — and a
  stance tap from an older chapter is refused as
  ``stale_chapter`` inside the same state transition that
  advances the saga (``choose_stance(expected_chapter=...)``),
  never silently landed in the new chapter.  ``None`` means
  "not ours": ordinary chat and other systems' picks are never
  eaten.  :func:`saga_menu_session` peeks ``opened_at`` so the
  binding's recency arbitration (core vs hub vs saga) can let
  the most recently opened menu claim a bare number.
* **Tick** — :func:`saga_tick_hook`, receipt-idempotent under
  ``<base_op>:saga``: the *same* op the wave-46 department tick
  hook already uses, so calling both (or swapping one for the
  other) replays the receipt and advances/mints/notifies
  nothing twice.  A duplicate returns empty events/notify.
* **Exactly-once** — message ids scope to op ids the binding
  way (tenant|member|command|message-id hash; no message id =
  no dedupe, a legit repeat is never false-deduped).  A receipt
  replay returns ``duplicate=True`` with an empty reply and no
  notify; a fresh message that re-chooses a stance is a
  *state* duplicate (``result["state_duplicate"]``) and still
  gets its "you already stood here" reply — the two are never
  conflated.  Notify intents are tenant-stamped and deduped by
  event key; delivery rides the shared ledger through
  :func:`handle_saga_command` when a ledger+transport are
  supplied, otherwise intents come back ``notify_pending``,
  labelled, never faked sent.  Money never moves here: stance
  and finale legs stay wave 46's deterministic ledger ops.

Tenant isolation is structural: sessions, receipts, reputation
and money all live in the tenant's own arena slice/ledger, op
ids are tenant-scoped, and a session minted in one room claims
nothing in another.  Fake legs only in tests; no network here.
"""
from __future__ import annotations

import hashlib
import re
import shlex
import time
from typing import Any, Callable, Iterable

from ..community.group_economy import canonical_member_key
from .wave46_saga import (SAGA_COMMAND_INTENTS, advance_saga,
                          dispatch_saga, ensure_saga_slice,
                          saga_menu_payloads, saga_view)

__all__ = [
    "SAGA_KINDS", "SAGA_MENU_KINDS", "SAGA_VERBS",
    "SAGA_SESSION_TTL_S", "catalog_entries", "control_entries",
    "help_text", "resolve_saga_command", "parse_saga_text",
    "classify_saga_verb", "is_saga_kind", "saga_op_id",
    "dispatch_saga_command", "handle_saga_command",
    "handle_saga_menu_text", "handle_saga_menu_reply",
    "saga_menu_session", "saga_home_action",
    "saga_parity_cells", "saga_wa_route", "saga_tick_hook",
    "saga_integrator_bundle", "audit_saga_routing",
]

#: The 5 saga primaries, in declared order.
SAGA_KINDS: tuple[str, ...] = tuple(
    c["name"] for c in SAGA_COMMAND_INTENTS)
#: Every saga reply opens the saga button menu (stance buttons
#: while a chapter is unchosen, rep/npc/history always), so all
#: five are menu kinds on WhatsApp/Telegram.
SAGA_MENU_KINDS: frozenset[str] = frozenset(SAGA_KINDS)
#: ``/arena <verb>`` namespace -> primary.  Bare ``/saga`` /
#: ``/renown`` are declared aliases, NOT registered here: bare
#: kinds belong to the control catalog's collision check (the
#: arena law), the integrator adjudicates them.
SAGA_VERBS: dict[str, str] = {
    "saga": "arena_saga",
    "saga_choose": "arena_saga_choose",
    "saga_rep": "arena_saga_rep",
    "renown": "arena_saga_rep",
    "saga_npc": "arena_saga_npc",
    "saga_history": "arena_saga_history",
}
#: Nested sub-verbs: ``/arena saga choose 1``.
_SAGA_SUBVERBS: dict[str, str] = {
    "": "arena_saga", "status": "arena_saga",
    "chapter": "arena_saga",
    "choose": "arena_saga_choose", "stance": "arena_saga_choose",
    "pick": "arena_saga_choose",
    "rep": "arena_saga_rep", "reputation": "arena_saga_rep",
    "renown": "arena_saga_rep", "titles": "arena_saga_rep",
    "npc": "arena_saga_npc", "memory": "arena_saga_npc",
    "people": "arena_saga_npc",
    "history": "arena_saga_history", "past": "arena_saga_history",
}
_VERB_OF = {kind: kind[len("arena_"):] for kind in SAGA_KINDS}
_READ_ONLY = {"arena_saga_rep", "arena_saga_npc",
              "arena_saga_history"}
#: Menu-session TTL, matching the core arena menu (engine).
SAGA_SESSION_TTL_S = 1800.0
_SESSION_CAP = 512

_HELP: dict[str, dict[str, str]] = {
    "arena_saga": {
        "what": "This season's generated saga: the open chapter, "
                "its dilemma and three stances to take. "
                "Living-world arena, per-tenant generated story; "
                "stance rewards are capped specs paid via the "
                "arena ledger, equal whichever stance you take.",
        "usage": "/arena_saga · /arena saga",
        "example": "/arena saga",
        "related": "/arena_saga_choose · /arena_saga_rep · /arena",
        "short": "This season's saga chapter — /arena_saga"},
    "arena_saga_choose": {
        "what": "Take a stance in the open saga chapter: moves "
                "your reputation, is remembered by the chapter "
                "NPC, and bends the world at chapter close. One "
                "stance per member per chapter, exactly once.",
        "usage": "/arena_saga_choose <1|2|3> · "
                 "/arena saga choose <1|2|3>",
        "example": "/arena saga choose 1",
        "related": "/arena_saga · /arena_saga_rep · /arena",
        "short": "Take a saga stance — /arena_saga_choose"},
    "arena_saga_rep": {
        "what": "Your saga reputation axes (civic/market/shadow/"
                "heart), generated title and the next title "
                "ladder. Standing, not currency.",
        "usage": "/arena_saga_rep · /arena saga rep",
        "example": "/arena saga rep",
        "related": "/arena_saga · /arena_saga_npc · /arena",
        "short": "Reputation & title — /arena_saga_rep"},
    "arena_saga_npc": {
        "what": "Who in the saga remembers you: NPC warmth, "
                "trust, grudges and the deeds they remember, "
                "across chapters and seasons.",
        "usage": "/arena_saga_npc [name] · /arena saga npc [name]",
        "example": "/arena saga npc",
        "related": "/arena_saga · /arena_saga_rep · /arena",
        "short": "Who remembers you — /arena_saga_npc"},
    "arena_saga_history": {
        "what": "Past sagas of this world and how the group "
                "ended them, epithets included.",
        "usage": "/arena_saga_history · /arena saga history",
        "example": "/arena saga history",
        "related": "/arena_saga · /arena_chronicle · /arena",
        "short": "Past sagas — /arena_saga_history"},
}


def _arity(args: str) -> tuple[int, int | None]:
    text = str(args or "").strip()
    if not text:
        return (0, 0)
    required = len(re.findall(r"<[^>]+>", text))
    optional = len(re.findall(r"\[[^\]]+\]", text))
    if "|" in text and required == 0:
        optional = max(optional, 1)
    return (required, None if optional else required)


def catalog_entries() -> list[dict[str, Any]]:
    """The 5 saga intents as integrator-ready catalog data, in
    the ``commands.catalog_entries`` shape plus control/help/
    parity fields, so no translation layer is needed."""
    entries = []
    for intent in SAGA_COMMAND_INTENTS:
        name = intent["name"]
        verb = _VERB_OF[name]
        entries.append({
            "name": name, "verb": verb,
            "aliases": list(intent.get("aliases") or []),
            "args": intent.get("args") or "",
            "arity": _arity(intent.get("args") or ""),
            # control-catalog arity: (0, None), dispatch owns
            # usage — the law every arena primary already rides
            "control_arity": (0, None),
            "phase": intent.get("phase") or "any",
            "menu": intent.get("menu"),
            "menu_kind": name in SAGA_MENU_KINDS,
            "blurb": intent.get("blurb") or "",
            "usage": f"/{name} {intent.get('args') or ''}".strip(),
            "verb_usage": f"/arena {verb} "
                          f"{intent.get('args') or ''}".strip(),
            "example": _HELP[name]["example"],
            "help": dict(_HELP[name]),
            "list_group": "living-world arena — seasons · "
                          "nightlife · governance",
            "handler": "nomorals.arena.wave47_saga_routing."
                       "dispatch_saga_command",
            "scope": "group",
            "admin_only": False,
            "mutating": name not in _READ_ONLY,
            "department": "arena",
            "subsystem": "saga",
        })
    return entries


def control_entries() -> list[dict[str, Any]]:
    """Rows shaped for the control catalog tables: primaries,
    arity, help, list group, short title."""
    return [{
        "kind": e["name"],
        "arity": e["control_arity"],
        "precise_arity": e["arity"],
        "help": {k: e["help"][k]
                 for k in ("what", "usage", "example", "related")},
        "short": e["help"]["short"],
        "list_group": e["list_group"],
        "menu_kind": e["menu_kind"],
    } for e in catalog_entries()]


def help_text() -> str:
    lines = ["📖 Saga — the story this world is living"]
    for e in catalog_entries():
        lines.append(f"{e['example']} — {e['blurb']}")
    lines.append("Buttons ride every reply; replying with a "
                 "number works on any route.")
    return "\n".join(lines)


_BY_NAME = {e["name"]: e for e in catalog_entries()}


def resolve_saga_command(token: Any) -> dict[str, Any] | None:
    """Resolve ``/arena_saga_choose``, ``saga_choose`` or a
    declared alias to its catalog entry, or None.  Bare aliases
    resolve here for parsing; registering them as bare kinds is
    the integrator's collision call."""
    raw = str(token or "").strip().lower().lstrip("/")
    raw = raw.split("@")[0]
    if raw in _BY_NAME:
        return dict(_BY_NAME[raw])
    kind = SAGA_VERBS.get(raw)
    return dict(_BY_NAME[kind]) if kind else None


def classify_saga_verb(verb: str) -> str | None:
    """``/arena <verb>`` -> saga primary, or None when the verb
    is not the saga's (preserved PvP/content verbs included —
    none of them is a saga verb, pinned by tests)."""
    token = str(verb or "").strip().lower().lstrip("/")
    return SAGA_VERBS.get(token)


def is_saga_kind(kind: str) -> bool:
    return str(kind or "").strip().lower().lstrip("/") \
        in SAGA_KINDS


def parse_saga_text(text: Any) -> dict[str, Any] | None:
    """Parse saga command text into ``{command, args, entry}``;
    None if not a saga command.  Forms: ``/arena_saga_choose 1``,
    ``/arena saga choose 1``, ``/arena saga_choose 1``,
    ``/arena_saga_npc "Ada Lovelace"``, bare declared aliases
    (``saga``, ``saga_choose 1``)."""
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        parts = shlex.split(raw)
    except ValueError:
        parts = raw.split()
    if not parts:
        return None
    head = parts[0].lower().lstrip("/").split("@")[0]
    if head == "arena" and len(parts) > 1:
        verb = parts[1].lower()
        if verb == "saga":
            sub = parts[2].lower() if len(parts) > 2 else ""
            kind = _SAGA_SUBVERBS.get(sub)
            if kind is None:
                return None
            args = parts[3:] if sub else parts[2:]
            return {"command": kind, "args": args,
                    "entry": dict(_BY_NAME[kind])}
        kind = classify_saga_verb(verb)
        if kind:
            return {"command": kind, "args": parts[2:],
                    "entry": dict(_BY_NAME[kind])}
        return None
    entry = resolve_saga_command(head)
    if entry:
        return {"command": entry["name"], "args": parts[1:],
                "entry": entry}
    return None


def saga_op_id(tenant: str, member: str, command: str,
               message_id: str) -> str:
    """Scoped exactly-once op id from the platform message id,
    the binding way.  No message id = no op id: a legitimately
    repeated command is never false-deduped."""
    if not str(message_id or "").strip():
        return ""
    material = f"{tenant}|{member}|{command}|{message_id}"
    digest = hashlib.sha256(material.encode()).hexdigest()[:24]
    return f"arena-cmd:{digest}"


# ── notify normalization ─────────────────────────────────────────

def _stamp_notify(intents: Iterable[dict[str, Any]] | None,
                  tenant: str) -> list[dict[str, Any]]:
    """Tenant-stamp + dedupe notify intents by event key.  An
    intent without a key gets a deterministic one from its
    content, so the delivery ledger can still dedupe it —
    an un-keyed intent is how a retry double-sends."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for intent in intents or []:
        if not isinstance(intent, dict):
            continue
        row = dict(intent)
        row["tenant"] = tenant
        row.setdefault("member", "group")
        if not row.get("event_key"):
            fp = hashlib.sha256(
                f"{row.get('kind')}|{row.get('member')}|"
                f"{row.get('text')}".encode()).hexdigest()[:16]
            row["event_key"] = f"arena:saga:note:{fp}"
        key = (str(row["member"]), str(row["event_key"]))
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


# ── menu sessions ────────────────────────────────────────────────

def _open_chapter_id(state: dict[str, Any]) -> tuple[str, str]:
    saga = (state.get("saga") or {}).get("current") or {}
    chapter = next((c for c in saga.get("chapters") or []
                    if c.get("status") == "open"), None)
    return (str(saga.get("id") or ""),
            str((chapter or {}).get("id") or ""))


def _record_session(arena: Any, tenant: str, member: str,
                    menu: dict[str, Any], view: dict[str, Any],
                    *, op_id: str, now: float | None) -> bool:
    """Record the member's live saga menu session, bound to the
    saga/chapter the menu was minted for.  If the chapter moved
    between render and record, the session is NOT recorded —
    a bare number must never resolve against a menu whose
    chapter is already gone; the member reopens."""
    key = canonical_member_key(member)
    if not key:
        return False
    view_chapter = str(((view or {}).get("chapter") or {})
                       .get("id") or "")
    actions = [dict(a) for a in menu.get("actions") or []]

    def fn(state, cfg, moment, base_op):
        slice_ = ensure_saga_slice(state)
        saga_id, chapter_id = _open_chapter_id(state)
        if view_chapter and chapter_id != view_chapter:
            return {"ok": False, "reason": "chapter_moved",
                    "recorded": False}
        sessions = slice_.setdefault("menu_sessions", {})
        for stale in [k for k, v in sessions.items()
                      if float((v or {}).get("expires_at") or 0)
                      <= moment]:
            sessions.pop(stale, None)
        sessions[key] = {
            "menu": "saga", "saga": saga_id,
            "chapter": chapter_id, "actions": actions,
            "opened_at": moment,
            "expires_at": moment + SAGA_SESSION_TTL_S}
        while len(sessions) > _SESSION_CAP:
            oldest = min(sessions,
                         key=lambda k: float(
                             sessions[k].get("opened_at") or 0))
            sessions.pop(oldest, None)
        return {"ok": True, "recorded": True,
                "chapter": chapter_id}

    result = arena._run(
        tenant, f"{op_id}:session" if op_id else "", now, fn)
    return bool(result.get("recorded"))


def saga_menu_session(arena: Any, tenant: str, member: str, *,
                      now: float | None = None) -> dict[str, Any]:
    """Peek (never consume) the member's live saga menu session,
    the ``engine.menu_session`` shape plus saga/chapter binding,
    so surface recency arbitration can compare ``opened_at``
    across core/hub/saga menus."""
    def fn(state, cfg, moment):
        key = canonical_member_key(member)
        session = ((state.get("saga") or {})
                   .get("menu_sessions") or {}).get(key) or {}
        live = bool(session) and float(
            session.get("expires_at") or 0) > moment
        return {
            "ok": True, "live": live,
            "menu": "saga" if live else None,
            "saga": session.get("saga") if live else None,
            "chapter": session.get("chapter") if live else None,
            "actions": list(session.get("actions") or [])
            if live else [],
            "action_ids": [a.get("id") for a in
                           session.get("actions") or []]
            if live else [],
            "opened_at": float(session.get("opened_at") or 0.0)
            if live else 0.0,
            "expires_at": float(session.get("expires_at") or 0.0)
            if live else 0.0}
    return arena._read(tenant, now, fn)


def _receipt_seen(arena: Any, tenant: str, op_id: str,
                  now: float | None) -> bool:
    if not op_id:
        return False
    return bool(arena._read(
        tenant, now,
        lambda state, cfg, moment:
        {"seen": op_id in (state.get("receipts") or {})})["seen"])


def saga_home_action() -> dict[str, Any]:
    """The home-menu entry the integrator adds so the saga is
    discoverable from ``arena_home`` (one MenuAction row)."""
    return {"id": "saga", "label": "📖 Saga",
            "command": "arena_saga", "phase": "any",
            "hint": "this season's story"}


# ── command dispatch ─────────────────────────────────────────────

def dispatch_saga_command(
        arena: Any, tenant: str, member: str, command: str,
        args: Iterable[Any] = (), *, role: str = "member",
        now: float | None = None, op_id: str = "",
        message_id: str = "", platform: str = "",
        expected_chapter: str = "") -> dict[str, Any]:
    """Execute one saga primary; the ``commands.dispatch`` shape.

    ``reply`` is ready to send (plain text + numbered fallback),
    ``result`` carries the wave-46 result with button renders
    flattened in, ``notify`` the tenant-stamped exactly-once
    intents.  A receipt replay (same message id) is
    ``duplicate=True`` with empty reply/notify; a fresh
    re-choose is a state duplicate and still answers."""
    entry = resolve_saga_command(command)
    if entry is None or entry["name"] not in SAGA_KINDS:
        return {"ok": False, "command": str(command),
                "reason": "unknown_command",
                "reply": f"Unknown saga command: {command}. "
                         f"Try /arena saga.",
                "result": {"ok": False,
                           "reason": "unknown_command"},
                "notify": [], "duplicate": False}
    name = entry["name"]
    argv = [str(a) for a in (args or ())]
    key = canonical_member_key(member)
    if not key or key in ("group", "system"):
        return {"ok": False, "command": name,
                "verb": entry["verb"], "reason": "bad_member",
                "reply": "The saga needs a sender — run it from "
                         "your account in the chat.",
                "result": {"ok": False, "reason": "bad_member"},
                "notify": [], "duplicate": False}
    if not op_id and message_id:
        op_id = saga_op_id(tenant, member, name, message_id)
    receipt_replay = _receipt_seen(arena, tenant, op_id, now)

    usage = ""
    if name == "arena_saga_choose" and len(argv) != 1:
        usage = "Pick exactly one stance: /arena saga choose " \
                "<1|2|3> — or tap a button below."
    elif name in ("arena_saga", "arena_saga_rep",
                  "arena_saga_history") and argv:
        usage = f"Usage: {entry['verb_usage']}"
    if usage:
        result: dict[str, Any] = {
            "ok": False, "reason": "usage", "detail": usage,
            "usage": entry["verb_usage"], "notify": []}
    else:
        verb = {"arena_saga": "", "arena_saga_choose": "choose",
                "arena_saga_rep": "rep", "arena_saga_npc": "npc",
                "arena_saga_history": "history"}[name]
        try:
            result = dispatch_saga(
                arena, tenant, member, verb, argv, op_id=op_id,
                now=now, expected_chapter=expected_chapter)
        except Exception as exc:  # noqa: BLE001 - never crash chat
            result = {"ok": False, "reason": "arena_error",
                      "detail": f"{type(exc).__name__}: {exc}"[:200],
                      "notify": []}
        if not isinstance(result, dict):
            result = {"ok": False, "reason": "bad_result",
                      "notify": []}

    duplicate = bool(receipt_replay and result.get("duplicate"))
    if result.get("duplicate") and not duplicate:
        # state duplicate (already stood here), not a redelivery
        result = {**result, "state_duplicate": True}
        result.pop("duplicate", None)
    if duplicate:
        return {"ok": bool(result.get("ok")), "command": name,
                "verb": entry["verb"], "result": result,
                "reply": "", "notify": [], "duplicate": True}

    # attach the button menu to every answer (read verbs too:
    # parity means rep/npc/history are one tap from the chapter)
    view = result.get("view")
    if not isinstance(view, dict):
        view = arena._read(
            tenant, now,
            lambda state, cfg, moment:
            saga_view(state, cfg, member, moment))
    menu = result.get("menu")
    if not isinstance(menu, dict) or not menu.get("actions"):
        menu = saga_menu_payloads(view)
    result = {**result, "view": view, "menu": menu,
              "numbered": menu.get("numbered") or "",
              "whatsapp": menu.get("whatsapp"),
              "telegram": menu.get("telegram"),
              "actions": menu.get("actions") or [],
              "platform": platform or None}
    recorded = _record_session(arena, tenant, member, menu, view,
                               op_id=op_id, now=now)
    result["session_recorded"] = recorded
    plain = str(result.get("reply") or result.get("plain")
                or usage or "")
    reply = plain
    if menu.get("numbered"):
        reply = (plain + "\n\n" + menu["numbered"]).strip() \
            if plain else menu["numbered"]
    return {"ok": bool(result.get("ok")), "command": name,
            "verb": entry["verb"], "result": result,
            "reply": reply,
            "notify": _stamp_notify(result.get("notify"), tenant),
            "duplicate": False}


# ── button / menu-reply routing ──────────────────────────────────

_SAGA_ACTION_RE = re.compile(
    r"^saga(?:_choose_[123]|_rep|_npc|_history)?$")


def _action_from_text(text: str,
                      session: dict[str, Any]) -> str | None:
    """Resolve a reply to a saga action id, or None = not ours.
    Distinctive payloads claim without a session (a stale stance
    tap must be answered with a fresh menu, never eaten and
    never landed); bare numbers/labels claim only against a
    live session, so ordinary chat is never eaten."""
    raw = str(text or "").strip()
    if not raw:
        return None
    bare = raw.lstrip("/")
    if bare.startswith("ix:"):
        from ..social.chat.interactive import (
            resolve_wire_action_id)
        action_id = resolve_wire_action_id(bare)
        if _SAGA_ACTION_RE.match(action_id):
            return action_id
        return None
    if bare.startswith("arena:"):
        action_id = bare.split(":", 1)[1].strip()
        if _SAGA_ACTION_RE.match(action_id) or action_id == "home":
            return action_id
        return None
    if _SAGA_ACTION_RE.match(bare) and bare != "saga":
        return bare
    if not session.get("live"):
        return None
    actions = session.get("actions") or []
    if bare.isdigit():
        idx = int(bare) - 1
        if 0 <= idx < len(actions):
            return str(actions[idx].get("id") or "") or None
        return None
    low = bare.lower()
    for action in actions:
        label = str(action.get("label") or "").lower()
        unnumbered = re.sub(r"^\d+\.\s*", "", label)
        if low in (str(action.get("id") or "").lower(),
                   label, unnumbered):
            return str(action.get("id") or "") or None
    return None


def handle_saga_menu_text(
        arena: Any, tenant: str, member: str, text: str, *,
        role: str = "member", now: float | None = None,
        op_id: str = "", message_id: str = "",
        platform: str = "") -> dict[str, Any] | None:
    """Button payload / bare number / label -> saga leaf dispatch.

    ``None`` = not a saga menu reply.  A claimed reply dispatches
    exactly once per message id (the leaf receipt is the marker;
    read leaves write one), a stance tap is chapter-bound to the
    session that minted it, and ``home`` returns a delegate
    marker for the core menu instead of pretending to own it."""
    key = canonical_member_key(member)
    if not key or key in ("group", "system"):
        return None
    session = saga_menu_session(arena, tenant, member, now=now)
    action_id = _action_from_text(text, session)
    if action_id is None:
        return None
    if not op_id and message_id:
        op_id = saga_op_id(tenant, member, "menu_reply",
                           message_id)
    if _receipt_seen(arena, tenant, op_id, now):
        return {"ok": True, "command": None, "action": action_id,
                "reply": "", "result": {"ok": True,
                                        "duplicate": True},
                "notify": [], "duplicate": True}
    if action_id == "home":
        def clear(state, cfg, moment, base_op):
            slice_ = ensure_saga_slice(state)
            (slice_.get("menu_sessions") or {}).pop(key, None)
            return {"ok": True, "command": "arena_home",
                    "delegate": True, "action": "home"}
        marker = arena._run(tenant, op_id, now, clear)
        return {"ok": True, "command": "arena_home",
                "action": "home", "delegate": True, "reply": "",
                "result": marker, "notify": [],
                "duplicate": bool(marker.get("duplicate"))}
    if action_id.startswith("saga_choose_"):
        stance_n = action_id.rsplit("_", 1)[1]
        if not session.get("live"):
            # stale/foreign tap: answer with the current chapter,
            # choose nothing.  Status rides the menu op so a
            # redelivery of this tap is duplicate-suppressed.
            out = dispatch_saga_command(
                arena, tenant, member, "arena_saga", (),
                role=role, now=now, op_id=op_id,
                platform=platform)
            out["ok"] = False
            out["command"] = "arena_saga_choose"
            out["action"] = action_id
            out["result"] = {**out["result"], "ok": False,
                             "reason": "stale_menu"}
            if not out.get("duplicate"):
                out["reply"] = (
                    "That button is from an older menu — "
                    "nothing was chosen. Here is where the saga "
                    "stands:\n\n" + out["reply"])
            return out
        out = dispatch_saga_command(
            arena, tenant, member, "arena_saga_choose",
            (stance_n,), role=role, now=now, op_id=op_id,
            platform=platform,
            expected_chapter=str(session.get("chapter") or ""))
        out["action"] = action_id
        if out["result"].get("reason") == "stale_chapter" \
                and not out.get("duplicate"):
            out["reply"] = (
                "That chapter has already resolved — nothing "
                "was chosen in the new one.\n\n" + out["reply"])
        return out
    command = {"saga": "arena_saga", "saga_rep": "arena_saga_rep",
               "saga_npc": "arena_saga_npc",
               "saga_history": "arena_saga_history"}[action_id]
    out = dispatch_saga_command(
        arena, tenant, member, command, (), role=role, now=now,
        op_id=op_id, platform=platform)
    out["action"] = action_id
    if op_id and command in _READ_ONLY and not out.get("duplicate"):
        # read leaves store no receipt; write the marker so a
        # redelivered tap is suppressed instead of re-answered
        arena._run(tenant, op_id, now,
                   lambda state, cfg, moment, base_op: {
                       "ok": True, "command": command,
                       "action": action_id, "menu_reply": True})
    return out


# ── ctx adapters (binding-shaped) ────────────────────────────────

def _ctx_field(ctx: Any, name: str, default: Any = "") -> Any:
    if isinstance(ctx, dict):
        return ctx.get(name, default)
    return getattr(ctx, name, default)


def _finish_ctx(out: dict[str, Any], ctx: Any, *,
                context: Any, ledger: Any, gateway: Any,
                transport: Callable | None,
                now: float | None) -> dict[str, Any]:
    """The ``binding.ArenaResult`` shape as a dict: platform menu
    render, WA route descriptor, notify delivered exactly once
    through the shared ledger when legs are supplied, pending
    (labelled) otherwise."""
    tenant = str(_ctx_field(ctx, "tenant") or "")
    member = str(_ctx_field(ctx, "member") or "")
    platform = str(_ctx_field(ctx, "platform") or "").lower()
    result = out.get("result") or {}
    duplicate = bool(out.get("duplicate"))
    menu = None
    wa_route = None
    if not duplicate:
        if platform == "whatsapp" and result.get("whatsapp"):
            menu = dict(result["whatsapp"])
            wa_route = saga_wa_route(
                out.get("command") or "arena_saga",
                chat_kind=str(_ctx_field(ctx, "chat_kind")
                              or "group"))
        elif platform.startswith("telegram") \
                and result.get("telegram"):
            menu = dict(result["telegram"])
    notify = [] if duplicate else list(out.get("notify") or [])
    delivered: list[dict[str, Any]] = []
    pending = notify
    if notify and ledger is not None and transport is not None:
        from .binding import deliver_arena_notifications
        delivery = deliver_arena_notifications(
            notify, context=context, ledger=ledger,
            gateway=gateway, transport=transport,
            surface=str(_ctx_field(ctx, "surface") or "arena"),
            now=now)
        delivered = delivery["delivered"]
        pending = delivery["pending"]
    return {"ok": bool(out.get("ok")),
            "command": out.get("command"),
            "action": out.get("action"),
            "delegate": bool(out.get("delegate")),
            "reply": "" if duplicate else str(out.get("reply")
                                              or ""),
            "tenant": tenant, "member": member,
            "role": str(_ctx_field(ctx, "role") or "member"),
            "duplicate": duplicate, "result": result,
            "menu": menu, "wa_route": wa_route,
            "notify": notify,
            "notify_delivered": delivered,
            "notify_pending": pending}


def handle_saga_command(
        kind: str, tail: str, ctx: Any, *, arena: Any,
        context: Any = None, ledger: Any = None,
        gateway: Any = None,
        transport: Callable | None = None,
        now: float | None = None) -> dict[str, Any] | None:
    """``binding.handle_arena_command``-shaped saga route.
    ``None`` = not ours.  Accepts the 5 primaries and the
    ``arena`` kind with a saga verb/sub-verb tail."""
    token = str(kind or "").strip().lower().lstrip("/")
    token = token.split("@")[0]
    if token == "arena":
        parsed = parse_saga_text(f"/arena {tail}".strip())
        if parsed is None:
            return None
        command, args = parsed["command"], parsed["args"]
    elif token in SAGA_KINDS:
        command = token
        try:
            args = shlex.split(str(tail or ""))
        except ValueError:
            args = str(tail or "").split()
    else:
        return None
    tenant = str(_ctx_field(ctx, "tenant") or "")
    member = str(_ctx_field(ctx, "member") or "")
    if not member:
        return {"ok": False, "command": command,
                "reply": "arena needs a sender — run it from "
                         "your account in the chat.",
                "tenant": tenant, "member": "",
                "role": str(_ctx_field(ctx, "role") or "member"),
                "duplicate": False, "result": {"ok": False,
                                               "reason":
                                               "bad_member"},
                "menu": None, "wa_route": None, "notify": [],
                "notify_delivered": [], "notify_pending": []}
    out = dispatch_saga_command(
        arena, tenant, member, command, args,
        role=str(_ctx_field(ctx, "role") or "member"), now=now,
        message_id=str(_ctx_field(ctx, "message_id") or ""),
        platform=str(_ctx_field(ctx, "platform") or ""))
    return _finish_ctx(out, ctx, context=context, ledger=ledger,
                       gateway=gateway, transport=transport,
                       now=now)


def handle_saga_menu_reply(
        text: str, ctx: Any, *, arena: Any,
        context: Any = None, ledger: Any = None,
        gateway: Any = None,
        transport: Callable | None = None,
        now: float | None = None) -> dict[str, Any] | None:
    """``binding.handle_arena_menu_text``-shaped saga route."""
    out = handle_saga_menu_text(
        arena, str(_ctx_field(ctx, "tenant") or ""),
        str(_ctx_field(ctx, "member") or ""), text,
        role=str(_ctx_field(ctx, "role") or "member"), now=now,
        message_id=str(_ctx_field(ctx, "message_id") or ""),
        platform=str(_ctx_field(ctx, "platform") or ""))
    if out is None:
        return None
    return _finish_ctx(out, ctx, context=context, ledger=ledger,
                       gateway=gateway, transport=transport,
                       now=now)


# ── parity ───────────────────────────────────────────────────────

def saga_parity_cells() -> tuple[dict[str, Any], ...]:
    """Kind x surface parity cells, the ``wa_routes`` shape.
    Buttons are code-rendered, not live-probed: ``degraded``
    with the numbered fallback as remedy until a real WA/TG tap
    is proven with Stephanie.  No cell claims live proof."""
    cells = []
    for kind in SAGA_KINDS:
        for surface, verdict, reason, remedy in (
            ("wa-whatsmeow", "degraded",
             "buttons/list render partial on bridge; numbered "
             "text rides as body",
             "reply with a number — same leaf a tap dispatches"),
            ("wa-baileys", "degraded",
             "buttons/list render partial on bridge; numbered "
             "text rides as body",
             "reply with a number — same leaf a tap dispatches"),
            ("wa-cloud", "platform-limited",
             "Cloud API not provisioned; DM-only with 24h "
             "window when it is",
             "group saga runs on the bridges; cloud joins DM "
             "tenants when provisioned"),
            ("wa-official", "platform-limited",
             "official client renders but Devon cannot drive it",
             "send via wa-whatsmeow/wa-baileys"),
            ("telegram", "degraded",
             "inline keyboard code-rendered inside the 64-byte "
             "callback budget; live tap not yet probed",
             "numbered text fallback in the same reply"),
            ("text", "works",
             "text command in, text reply out; numbered menu "
             "resolves against the live saga session", ""),
        ):
            cells.append({"command": kind, "surface": surface,
                          "verdict": verdict, "reason": reason,
                          "remedy": remedy, "probed": False})
    return tuple(cells)


def saga_wa_route(command: str, *, chat_kind: str = "group",
                  health: Any = None,
                  prefer: Iterable[str] = ()) -> dict[str, Any]:
    """Best WA route + render shape for one saga command, the
    ``arena_wa_route`` shape (all saga kinds are menu kinds)."""
    kind = str(command or "").strip().lower().lstrip("/")
    if kind not in SAGA_KINDS:
        raise KeyError(f"unknown saga command {command!r}")
    candidates = ["wa-whatsmeow", "wa-baileys"]
    preference = tuple(prefer)
    # whatsmeow first (default engine), caller preference wins
    order = {rid: i for i, rid in enumerate(candidates)}
    candidates.sort(key=lambda rid: (
        preference.index(rid) if rid in preference
        else len(preference) + order[rid]))
    return {
        "command": kind, "chat_kind": chat_kind,
        "route": candidates[0], "candidates": candidates,
        "rejected": {
            "wa-cloud": "not provisioned (DM-only when it is)",
            "wa-official": "official client surface "
                           "(not programmable)"},
        "support": "partial",
        "render": "buttons_or_list+numbered",
        "fallback": "numbered text menu; reply with a number "
                    "(handle_saga_menu_text dispatches the same "
                    "leaf a tap would)",
    }


# ── tick ─────────────────────────────────────────────────────────

def saga_tick_hook(arena: Any, tenant: str, *, base_op: str,
                   now: float | None = None,
                   credit: Callable | None = None
                   ) -> dict[str, Any]:
    """One saga tick: genesis / chapter unlock-close / finale /
    pending-payout retry / warmth decay, receipt-idempotent
    under ``<base_op>:saga`` — the identical op the wave-46
    department hook uses, so both firing (or an integrator swap)
    advances/mints/notifies nothing twice.  A duplicate returns
    empty events/notify.  Reward legs ride the canonical
    ``EconomyBinding.credit_earn`` unless a fake leg is injected
    (tests)."""
    if credit is None:
        economy = getattr(arena, "economy", None)
        if economy is not None:
            from .tick_hooks import EconomyBinding
            credit = EconomyBinding(economy).credit_earn
    moment = float(now if now is not None else time.time())

    def fn(state, cfg, when, _base_op):
        return advance_saga(state, tenant, cfg, when,
                            credit=credit)

    result = arena._run(tenant, f"{base_op}:saga", moment, fn)
    if result.get("duplicate"):
        return {**result, "events": [], "notify": [],
                "duplicate": True}
    return {**result,
            "notify": _stamp_notify(result.get("notify"), tenant)}


# ── integrator bundle + audit ────────────────────────────────────

def saga_integrator_bundle() -> dict[str, Any]:
    """Everything the integrator wires, in one object: kinds,
    verbs, catalog/control rows, WA menu kinds, parity cells,
    home action, tick hook identity and handler paths.  The
    shared-registry edits themselves are listed in
    ``git history``."""
    return {
        "kinds": list(SAGA_KINDS),
        "menu_kinds": sorted(SAGA_MENU_KINDS),
        "verbs": dict(SAGA_VERBS),
        "catalog": catalog_entries(),
        "control": control_entries(),
        "parity_cells": [dict(c) for c in saga_parity_cells()],
        "home_action": saga_home_action(),
        "tick_hook": {"name": "saga", "op_suffix": ":saga",
                      "handler": "nomorals.arena."
                                 "wave47_saga_routing."
                                 "saga_tick_hook"},
        "handlers": {
            "command": "nomorals.arena.wave47_saga_routing."
                       "handle_saga_command",
            "menu_reply": "nomorals.arena.wave47_saga_routing."
                          "handle_saga_menu_reply",
            "dispatch": "nomorals.arena.wave47_saga_routing."
                        "dispatch_saga_command",
            "session_peek": "nomorals.arena.wave47_saga_routing."
                            "saga_menu_session",
        },
    }


def audit_saga_routing() -> dict[str, Any]:
    """Self-audit against the live arena catalog: saga kinds and
    ``/arena`` verbs must not collide with the 61 core intents,
    department/life primaries or preserved PvP/content verbs.
    Returns ``{ok, collisions}``; never raises on drift — it
    names it."""
    collisions: list[str] = []
    try:
        from .binding import ALL_ARENA_KINDS, PRESERVED_ARENA_VERBS
        from .commands import catalog_entries as core_catalog
        core_kinds = {e["name"] for e in core_catalog()}
        core_verbs = {e["verb"] for e in core_catalog()}
        for kind in SAGA_KINDS:
            if kind in core_kinds:
                collisions.append(f"{kind} in core catalog")
            if kind in ALL_ARENA_KINDS and kind not in core_kinds:
                # already routed by the integrator: not a
                # collision, but say so plainly
                pass
        for verb in SAGA_VERBS:
            if verb in PRESERVED_ARENA_VERBS:
                collisions.append(f"verb {verb} preserved")
            if verb in core_verbs:
                collisions.append(f"verb {verb} in core catalog")
    except Exception as exc:  # noqa: BLE001 - audit names drift
        collisions.append(f"audit_error: {type(exc).__name__}: "
                          f"{exc}"[:200])
    return {"ok": not collisions, "collisions": collisions,
            "kinds": list(SAGA_KINDS),
            "verbs": dict(SAGA_VERBS)}
