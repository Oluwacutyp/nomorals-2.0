"""WA/TG host wiring for Devon economy doors (host-wire lane).

The septorch organ already mints UX cards + signed button
payloads and revalidates taps server-side, and the arena
already owns vault (empire safe) + paycheck — but nothing on
the WhatsApp/Telegram host routed plain words or those buttons
into them, so shops/browse/war/quick-buy/next-actions were
tool-only and vault/paycheck were slash-only.  This module is
that host route, shared by both surfaces (parity by
construction: one parser, one dispatch, surface only caps
buttons via ``ux_card``):

* Plain words (exact phrases only — ordinary chat is never
  eaten): ``shops``, ``browse [kind|query] [page N]``, ``shop``,
  ``war``/``wars``/``joint clash``, ``quick buy <item> [xN]``,
  ``next actions``, ``vault [deposit|withdraw <amt>]``,
  ``paycheck [claim]`` (optional ``devon`` prefix).
* Buttons: every reply carries bound ``ix:`` menu actions
  (``arena:devon-<token>``) whose signed septorch payload lives
  in this registry, never on the wire; a tap revalidates the
  bound actor + write expiry here, then dispatches the action
  directly (the organ's payload-tap door now requires a
  delivery-activated registration this arena lane does not
  mint — faking activation would weaken that gate; the bound
  ``ix:`` menu + this registry are the delivery binding).  Vault/paycheck/next
  doors ride every card beside the organ's own next actions.
* Exactly once: the platform message id scopes an op id
  (tenant+member+message).  Writes pass it to the organ
  (receipt replay), reads claim it in a bounded seen registry
  (redelivery stands down empty), vault/paycheck delegate to
  ``handle_arena_command`` whose op id already dedupes.
  No message id = no dedupe claim, never a false duplicate.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from typing import Any

__all__ = ["parse_host_plain", "handle_host_text",
           "is_host_tap", "HOST_PLAIN_EXAMPLES"]

HOST_PLAIN_EXAMPLES = (
    "shops", "browse war", "browse shops page 2", "war",
    "joint clash", "quick buy medkit x5", "next actions",
    "vault", "vault deposit all", "paycheck", "paycheck claim")

_LOCK = threading.Lock()
_TOKENS: dict[str, tuple[float, dict[str, Any]]] = {}
_SEEN: dict[str, float] = {}
_TOKEN_TTL_S = 1800.0
_MAX_TOKENS = 4096
_MAX_SEEN = 8192

_PAGE_RE = re.compile(r"\bpage\s+(\d{1,4})\s*$")
_QTY_RE = re.compile(r"(?:\bx\s*(\d{1,4})|\bqty\s*=?\s*(\d{1,4}))\s*$")


def parse_host_plain(text: str) -> tuple[str, dict[str, Any]] | None:
    """Exact plain phrase -> (door, params); None = ordinary chat."""
    raw = " ".join(str(text or "").strip().lower().split())
    raw = raw.strip("!.?")
    if raw.startswith("devon "):
        raw = raw[6:]
    if not raw or raw.startswith(("/", ".")):
        return None
    page = 1
    m = _PAGE_RE.search(raw)
    if m:
        page = int(m.group(1))
        raw = raw[:m.start()].strip()
    if raw in ("shops", "all shops", "shop list"):
        return "shops", {"page": page}
    if raw == "shop":
        return "shop", {"page": page}
    if raw == "browse" or raw.startswith("browse "):
        tail = raw[6:].strip()
        if tail in ("", "shops", "all"):
            return "browse", {"page": page}
        if " " not in tail:
            return "browse", {"kind": tail, "page": page}
        return "browse", {"query": tail, "page": page}
    if raw in ("war", "wars", "war board", "house war"):
        return "wars", {}
    if raw in ("joint clash", "joint war", "war joint"):
        return "war_joint_list", {}
    if raw.startswith(("quick buy ", "quick-buy ")):
        tail = raw.split(" ", 2)[-1].strip() \
            if raw.startswith("quick buy") else raw[10:].strip()
        qty = 1
        qm = _QTY_RE.search(tail)
        if qm:
            qty = int(qm.group(1) or qm.group(2))
            tail = tail[:qm.start()].strip()
        item = tail.replace(" ", "-")
        if not item or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", item):
            return None
        return "quick_buy", {"item": item, "qty": qty}
    if raw in ("next actions", "next moves", "what next",
               "my next actions", "next action"):
        return "next_actions", {}
    if raw in ("vault", "my vault", "personal vault"):
        return "vault", {"args": ""}
    if raw.startswith(("vault ", "personal vault ")):
        tail = raw.split("vault ", 1)[1].strip()
        if re.fullmatch(
                r"(deposit|withdraw|statement)"
                r"( (all|half|\d{1,12}|[0-9]{1,3}%))?", tail):
            return "vault", {"args": tail}
        return None
    if raw in ("paycheck", "my paycheck"):
        return "paycheck", {"args": ""}
    if raw in ("paycheck claim", "claim paycheck"):
        return "paycheck", {"args": "claim"}
    return None


def is_host_tap(bare: str) -> bool:
    return bool(re.fullmatch(
        r"(arena:)?devon-(vault|paycheck|next|[0-9a-f]{24})",
        str(bare or "").strip()))


def _op_id(ctx: Any, door: str) -> str:
    if not getattr(ctx, "message_id", ""):
        return ""
    material = (f"{ctx.tenant}|{ctx.member}|host:{door}|"
                f"{ctx.message_id}")
    return "host:" + hashlib.sha256(
        material.encode()).hexdigest()[:24]


def _claim_seen(op: str) -> bool:
    """True when this read op was already answered."""
    if not op:
        return False
    now = time.time()
    with _LOCK:
        if op in _SEEN:
            return True
        _SEEN[op] = now
        if len(_SEEN) > _MAX_SEEN:
            for key in sorted(_SEEN, key=_SEEN.get)[:1024]:
                _SEEN.pop(key, None)
    return False


def _register(payload: dict[str, Any]) -> str:
    token = hashlib.sha256(json.dumps(
        payload, sort_keys=True).encode()).hexdigest()[:24]
    now = time.time()
    with _LOCK:
        _TOKENS[token] = (now + _TOKEN_TTL_S, payload)
        if len(_TOKENS) > _MAX_TOKENS:
            for key in sorted(_TOKENS,
                              key=lambda k: _TOKENS[k][0])[:512]:
                _TOKENS.pop(key, None)
    return token


def _surface(ctx: Any) -> str:
    platform = str(getattr(ctx, "platform", "") or "").lower()
    return "telegram" if platform.startswith("telegram") \
        else "whatsapp"


def _result(ctx: Any, door: str, out: dict[str, Any], *,
            store_path: str = "") -> Any:
    from ..tools.septorch import ux_card
    from .binding import ArenaResult
    card = ux_card(out, surface=_surface(ctx),
                   actor=ctx.member,
                   scope="group" if ctx.chat_kind in
                   ("group", "channel") else "dm")
    actions: list[dict[str, str]] = []
    seen_labels: set[str] = set()
    for btn in (card.get("buttons") or [])[:5]:
        label = str(btn.get("label") or btn.get("action"))[:64]
        token = _register(dict(btn.get("payload") or {}))
        actions.append({"id": f"devon-{token}", "label": label,
                        "command": f"devon-{token}"})
        seen_labels.add(label.lower())
    for door_id, label in (("devon-next", "Next actions"),
                           ("devon-vault", "Vault"),
                           ("devon-paycheck", "Paycheck")):
        if label.lower() not in seen_labels and len(actions) < 8:
            actions.append({"id": door_id, "label": label,
                            "command": door_id})
    lines = list(card.get("lines") or [])
    if actions:
        lines.append("")
        lines += [f"{i + 1}. {a['label']}"
                  for i, a in enumerate(actions)]
        lines.append("Tap a button, or say it plain: "
                     "shops · browse war · quick buy medkit · "
                     "next actions · vault · paycheck")
    duplicate = bool(out.get("deduped"))
    return ArenaResult(
        ok=bool(out.get("ok")), command=f"host_{door}",
        reply="" if duplicate else "\n".join(lines).strip(),
        tenant=ctx.tenant, member=ctx.member, role=ctx.role,
        duplicate=duplicate,
        result={"menu": "devon", "menu_actions": actions,
                "host_wire": door, "septorch": out},
        menu={"rows": [{"title": a["label"]} for a in actions]}
        if actions and not duplicate else None)


def _dispatch_door(door: str, params: dict[str, Any], ctx: Any,
                   *, context: Any = None,
                   store_path: str = "") -> Any:
    from .binding import handle_arena_command
    if door in ("vault", "paycheck"):
        kind = "arena_empire_safe" if door == "vault" \
            else "arena_paycheck"
        return handle_arena_command(
            kind, str(params.get("args") or ""), ctx,
            context=context)
    from ..tools.septorch import septorch, septorch_is_write
    op = _op_id(ctx, door)
    if not septorch_is_write(door) and _claim_seen(op):
        from .binding import ArenaResult
        return ArenaResult(
            ok=True, command=f"host_{door}", reply="",
            tenant=ctx.tenant, member=ctx.member, role=ctx.role,
            duplicate=True,
            result={"host_wire": door, "duplicate": True})
    call = {k: v for k, v in params.items()
            if k in ("item", "qty", "kind", "query", "page")}
    out = septorch(door, player=ctx.member, actor=ctx.member,
                   op_id=op, store_path=store_path, **call)
    return _result(ctx, door, out, store_path=store_path)


def handle_host_text(text: str, ctx: Any, *,
                     context: Any = None,
                     store_path: str = "") -> Any | None:
    """Plain phrase or devon button tap -> ArenaResult | None."""
    raw = str(text or "").strip()
    if not raw or not getattr(ctx, "member", ""):
        return None
    bare = raw.lstrip("/")
    if is_host_tap(bare):
        door_id = bare.split("arena:", 1)[-1]
        if door_id == "devon-vault":
            return _dispatch_door("vault", {}, ctx,
                                  context=context,
                                  store_path=store_path)
        if door_id == "devon-paycheck":
            return _dispatch_door("paycheck", {}, ctx,
                                  context=context,
                                  store_path=store_path)
        if door_id == "devon-next":
            return _dispatch_door("next_actions", {}, ctx,
                                  context=context,
                                  store_path=store_path)
        token = door_id.split("-", 1)[1]
        with _LOCK:
            entry = _TOKENS.get(token)
        from .binding import ArenaResult
        if entry is None or entry[0] < time.time():
            return ArenaResult(
                ok=False, command="host_tap",
                reply="that button expired — say shops, browse "
                      "war, or next actions for a fresh card.",
                tenant=ctx.tenant, member=ctx.member,
                role=ctx.role,
                result={"host_wire": "tap", "expired": True})
        payload = entry[1]
        door = str(payload.get("action") or "tap")
        params = payload.get("params") \
            if isinstance(payload.get("params"), dict) else {}
        # Bound actor: a button only ever executes for the
        # member it was issued to (payload never rides wire).
        if str(payload.get("actor") or "") != ctx.member or \
                str(params.get("player") or ctx.member) \
                != ctx.member:
            return ArenaResult(
                ok=False, command="host_tap",
                reply="this button is for the person who "
                      "started it — say shops for your own card.",
                tenant=ctx.tenant, member=ctx.member,
                role=ctx.role,
                result={"host_wire": "tap",
                        "refused": "actor_bound"})
        from ..tools.septorch import septorch, septorch_is_write
        expires = payload.get("expires_at")
        if septorch_is_write(door) and isinstance(
                expires, (int, float)) and \
                time.time() > float(expires) + 300:
            return ArenaResult(
                ok=False, command="host_tap",
                reply="that button expired — nothing charged; "
                      "say shops for a fresh card.",
                tenant=ctx.tenant, member=ctx.member,
                role=ctx.role,
                result={"host_wire": "tap", "expired": True})
        op = _op_id(ctx, f"tap:{door}")
        if not septorch_is_write(door) and _claim_seen(op):
            return ArenaResult(
                ok=True, command="host_tap", reply="",
                tenant=ctx.tenant, member=ctx.member,
                role=ctx.role, duplicate=True,
                result={"host_wire": "tap", "duplicate": True})
        call = {k: v for k, v in params.items() if k in (
            "target", "symbol", "amount", "qty", "leverage",
            "item", "country", "query", "page", "limit",
            "kind", "symbols", "clan", "hours", "sort",
            "fill_slots", "setting")}
        out = septorch(door, player=ctx.member,
                       actor=ctx.member, op_id=op,
                       store_path=store_path, **call)
        if not isinstance(out, dict) or "action" not in out:
            note = str((out or {}).get("error")
                       or "that button didn't go through — "
                          "say shops for a fresh card.")
            return ArenaResult(
                ok=False, command="host_tap", reply=note,
                tenant=ctx.tenant, member=ctx.member,
                role=ctx.role,
                result={"host_wire": "tap", "septorch": out})
        return _result(ctx, door, out, store_path=store_path)
    parsed = parse_host_plain(raw)
    if parsed is None:
        return None
    door, params = parsed
    return _dispatch_door(door, params, ctx, context=context,
                          store_path=store_path)
