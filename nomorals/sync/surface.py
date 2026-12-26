"""Sync surfaces: shared construction, operations, chat handler.

One construction path for every surface — chat ``/sync``, the
``sync`` brain tool, the scheduler tick, and the CLI factory the
cmdline dispatch can call — mirroring what
``cmdline/commands/sync.py`` used to do inline: context → db →
store → engine, hub peer from settings, peer-db for a local store.

Operations return plain dicts (``{"ok": bool, ...}``); the chat
handler renders them as designed system messages (framed card,
copyable backticked commands, inline buttons that match what is
on screen, Home). Push and pull are honest directions now: push
only pushes, pull only pulls, ``both`` (or bare ``sync``) does
the two-way run.

Peer resolution order: an injected peer/store on the context
(``context._sync_peer`` / ``context._sync_peer_store`` or the same
keys in ``context.extras`` — the test/coordinator seam), then an
explicit ``--peer-db PATH``, then the hub (``--hub-url`` or the
``NM_HUB_URL`` setting). No peer configured is an honest answer
with the command that fixes it, never a fabricated sync.

Not-configured contract (wave-14G live log): an explicit owner
sync/preview/peer request with no peer answers ``ok: False`` with
``status="not_configured"`` and the exact remedy (``NM_HUB_URL``) —
the owner asked and it cannot run. The background scheduler tick
instead degrades to a labelled skip (``ok: True, skipped: True,
status="not_configured"``): a known configuration state must never
record as a job failure, raise through the scheduler as a
RuntimeError, or escalate as an unknown error every 15 minutes.
"""
from __future__ import annotations

import json
import socket
from dataclasses import dataclass
from typing import Any

from ..core.logging_setup import get_logger
from .config import SyncConfig
from .engine import AutoSync, LocalPeer, SyncEngine  # noqa: F401  (re-export)
from .http_peer import HttpSyncPeer
from .namespaces import NAMESPACE_TYPES
from .ns_store import (
    load_set,
    load_set_from_peer,
    merge_peer_namespaces,
    ns_key,
    save_namespace,
)
from .store import SyncStore

_log = get_logger(__name__)

__all__ = [
    "SyncSession",
    "build_engine",
    "build_peer",
    "build_session",
    "build_store",
    "control_sync",
    "device_id_for",
    "digest_op",
    "gc_op",
    "history_op",
    "ns_op",
    "peer_info_op",
    "preview_op",
    "resolve_peer",
    "run_sync",
    "run_sync_tick",
    "status_op",
]


# ── construction ─────────────────────────────────────────────────────

@dataclass
class SyncSession:
    """Everything one surface call needs, built once from context."""

    context: Any
    cfg: SyncConfig
    db: Any
    store: SyncStore
    engine: SyncEngine
    device_id: str


def device_id_for(context: Any, cfg: SyncConfig | None = None) -> str:
    cfg = cfg or SyncConfig.from_env()
    return (cfg.device_id
            or str(getattr(context, "device_id", "") or "").strip()
            or socket.gethostname())


def _db_for(context: Any) -> Any:
    db = getattr(context, "db", None)
    if db is not None:
        return db
    from pathlib import Path

    from ..storage.db import Database

    settings = getattr(context, "settings", None)
    home = getattr(settings, "home_path", None)
    home = Path(home) if home else Path.home() / ".nomorals"
    home.mkdir(parents=True, exist_ok=True)
    return Database(str(home / "nomorals.db"))


def build_store(context: Any,
                cfg: SyncConfig | None = None) -> SyncStore:
    """The local sync store for a context (CLI factory)."""
    cfg = cfg or SyncConfig.from_env()
    return SyncStore(_db_for(context), device_id=device_id_for(context, cfg))


def build_engine(context: Any, cfg: SyncConfig | None = None
                 ) -> tuple[SyncEngine, SyncStore]:
    """``(engine, store)`` for a context (CLI factory)."""
    session = build_session(context, cfg)
    return session.engine, session.store


def build_session(context: Any,
                  cfg: SyncConfig | None = None) -> SyncSession:
    cfg = cfg or SyncConfig.from_env()
    db = _db_for(context)
    device_id = device_id_for(context, cfg)
    store = SyncStore(db, device_id=device_id)
    engine = SyncEngine(
        db, store,
        retry_attempts=cfg.retries,
        retry_base_s=cfg.retry_base_s,
        retry_max_s=max(cfg.retry_base_s, cfg.retry_max_s),
    )
    return SyncSession(context=context, cfg=cfg, db=db, store=store,
                       engine=engine, device_id=device_id)


def _injected(context: Any, name: str) -> Any:
    value = getattr(context, name, None)
    if value is None:
        extras = getattr(context, "extras", None)
        if isinstance(extras, dict):
            value = extras.get(name.lstrip("_"))
    return value() if callable(value) else value


def build_peer(context: Any, cfg: SyncConfig | None = None, *,
               peer_db: str = "", hub_url: str = "",
               hub: bool = False) -> tuple[Any, str, str]:
    """``(peer, peer_id, error)`` — peer is None when unconfigured."""
    cfg = cfg or SyncConfig.from_env()
    injected_peer = _injected(context, "_sync_peer")
    if injected_peer is not None:
        return injected_peer, str(
            getattr(injected_peer, "peer_id", "peer")), ""
    injected_store = _injected(context, "_sync_peer_store")
    if injected_store is not None:
        return LocalPeer(injected_store), "peer", ""
    if peer_db:
        from ..storage.db import Database

        return (LocalPeer(SyncStore(Database(peer_db), device_id="peer")),
                str(peer_db), "")
    settings = getattr(context, "settings", None)
    hub_cfg = getattr(settings, "hub", None)
    url = (hub_url or str(getattr(hub_cfg, "url", "") or "")).strip()
    if hub and not url:
        return None, "", ("no hub URL — set NM_HUB_URL or pass "
                          "--hub-url <url>")
    if not url:
        return None, "", (
            "no sync peer configured — set NM_HUB_URL (device hub), "
            "or pass --peer-db <path> / --hub-url <url>")
    timeout = cfg.timeout_s or float(
        getattr(hub_cfg, "request_timeout", 30.0) or 30.0)
    peer = HttpSyncPeer(
        url,
        token=str(getattr(hub_cfg, "token", "") or ""),
        timeout=timeout,
        retries=cfg.retries or 1,
        pull_limit=cfg.pull_limit,
        push_max_bytes=cfg.push_max_bytes,
    )
    return peer, "hub", ""


def resolve_peer(session: SyncSession, **opts: Any
                 ) -> tuple[Any, str, str]:
    return build_peer(session.context, session.cfg, **opts)


#: Exact owner remedy for the not-configured state.
NOT_CONFIGURED_REMEDY = (
    "set NM_HUB_URL to the device hub URL, or pass "
    "--peer-db <path> / --hub-url <url> for a one-off sync; "
    "set NM_SYNC_MODE=off to disable the background tick. "
    "Devon/the owner can provision a peer herself at any time — "
    "the tick job stays registered and sync resumes automatically "
    "on the next tick once a peer is configured; nothing here "
    "restricts self-provisioning")


def _not_configured(error: str) -> dict[str, Any]:
    """Structured not-configured fields for explicit requests."""
    return {"status": "not_configured", "config_missing": True,
            "remedy_env_var": "NM_HUB_URL",
            "remedy": NOT_CONFIGURED_REMEDY, "error": error}


def _learn_tick_skip() -> None:
    """Sync department learning for a not-configured tick skip.

    True label ``pending`` (awaiting owner configuration): never
    success, never failure. Fail-open; detail carries no peer data.
    """
    try:
        from .department import record_outcome

        record_outcome("sync", "sync_tick", False, status="pending",
                       detail="not_configured: NM_HUB_URL unset; "
                              "tick skipped")
    except Exception:  # noqa: BLE001 - learning never breaks the tick
        _log.debug("sync tick learning record unavailable",
                   exc_info=True)


# ── operations (dicts; surfaces render) ──────────────────────────────

def _open_conflicts_summary(session: SyncSession) -> dict[str, Any]:
    """Open namespace conflicts, per namespace — the slice-5 addition.

    Record sync is last-write-wins (conflicts resolve inside the run
    and surface as ``conflicts_resolved``); namespace conflicts stay
    OPEN until a human (or a merge) resolves them, so a status that
    never names them hides live divergence. This summary is what
    ``status`` and a finished sync run report.
    """
    nset = _ns_set(session)
    per_ns: list[dict[str, Any]] = []
    total = 0
    for name in nset.names():
        ns = nset.get(name)
        if ns is None:
            continue
        count = len(ns.open_conflicts())
        if count:
            total += count
            per_ns.append({"name": name, "kind": ns.kind,
                           "count": count})
    return {"count": total, "namespaces": per_ns}


def status_op(session: SyncSession,
              peer_id: str | None = None) -> dict[str, Any]:
    from . import producers

    peer, resolved_id, peer_error = resolve_peer(session)
    peer_id = peer_id or resolved_id or "hub"
    st = session.engine.status(peer_id)
    fmt = session.engine.format_status(peer_id)
    conflicts = _open_conflicts_summary(session)
    if conflicts["count"]:
        detail = ", ".join(
            f"{row['name']} ({row['count']})"
            for row in conflicts["namespaces"])
        fmt += (f"\n  conflicts · {conflicts['count']} open "
                f"({detail}) — /sync ns conflicts")
    else:
        fmt += "\n  conflicts · none open"
    return {
        "ok": True,
        "status": st,
        "format": fmt,
        "open_conflicts": conflicts,
        "peer_configured": peer is not None,
        "peer_id": resolved_id or peer_id,
        "peer_error": peer_error,
        "peer_describe": (peer.describe()
                          if peer is not None and hasattr(peer, "describe")
                          else None),
        "namespaces": load_set(session.store, session.device_id).names(),
        "predefined_namespaces": producers.predefined_namespaces(),
        "config": session.cfg.to_dict(),
    }


def run_sync(session: SyncSession, direction: str = "both", *,
             peer_db: str = "", hub_url: str = "", hub: bool = False,
             publish: bool = True, apply: bool = True) -> dict[str, Any]:
    """One honest sync run in ``direction`` (push|pull|both).

    Producers publish before a push/both (so fresh organ state
    rides along) and apply after a pull/both (so merged state
    lands back in the organs). A direction that cannot run (no
    peer) answers honestly and moves nothing.
    """
    from . import producers

    if not isinstance(direction, str):
        return {"ok": False,
                "error": "direction must be push, pull or both"}
    direction = (direction or "both").strip().lower()
    if direction not in ("push", "pull", "both"):
        return {"ok": False,
                "error": f"direction must be push, pull or both — "
                         f"got {direction!r}"}
    peer, peer_id, error = resolve_peer(
        session, peer_db=peer_db, hub_url=hub_url, hub=hub)
    if peer is None:
        return {"ok": False, "direction": direction,
                **_not_configured(error)}
    out: dict[str, Any] = {"ok": True, "direction": direction,
                           "peer_id": peer_id}
    if publish and direction in ("push", "both"):
        out["publish"] = producers.publish_from_context(
            session.context, session.store, session.device_id)
    try:
        result = session.engine.sync(
            peer, peer_id=peer_id, direction=direction,
            chunk_size=session.cfg.chunk_size)
    except Exception as exc:  # noqa: BLE001 - surfaces report, never raise
        return {**out, "ok": False, "error": str(exc)}
    out["result"] = result.to_dict()
    out["format"] = result.format()
    # Slice 5: a sync run ends by naming what is still divergent.
    # Record conflicts resolved inside the run are in result
    # (conflicts_resolved); namespace conflicts stay open until
    # resolved, so report them here too — the run's "all clear" is
    # only honest when this count is 0.
    out["open_conflicts"] = _open_conflicts_summary(session)
    if apply and direction in ("pull", "both"):
        out["apply"] = producers.apply_to_context(
            session.context, session.store, session.device_id)
    return out


def run_sync_tick(context: Any,
                  cfg: SyncConfig | None = None) -> dict[str, Any]:
    """One scheduler tick: publish → two-way sync → apply.

    Never raises. No peer configured degrades honestly to a
    labelled skip (``ok: True, skipped: True,
    status="not_configured"`` with the exact ``NM_HUB_URL``
    remedy): it is a known configuration state, so the job records
    a quiet skip — not a failure, not a RuntimeError for error
    intelligence to escalate as unknown every interval. A real
    sync failure still answers ``ok: False``.
    """
    try:
        session = build_session(context, cfg)
        peer, _peer_id, error = resolve_peer(session)
        if peer is None:
            _learn_tick_skip()
            _log.info("sync tick skipped: %s", error)
            return {"ok": True, "skipped": True,
                    "direction": "both", **_not_configured(error)}
        return run_sync(session, "both")
    except Exception as exc:  # noqa: BLE001 - a tick never kills the job
        _log.warning("sync tick failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def preview_op(session: SyncSession, direction: str = "both", *,
               peer_db: str = "", hub_url: str = "",
               hub: bool = False) -> dict[str, Any]:
    peer, peer_id, error = resolve_peer(
        session, peer_db=peer_db, hub_url=hub_url, hub=hub)
    if peer is None:
        return {"ok": False, **_not_configured(error)}
    try:
        pv = session.engine.preview(
            peer, peer_id, direction=direction,
            key_cap=session.cfg.preview_key_cap)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "preview": pv.to_dict(),
            "format": pv.format(key_cap=session.cfg.preview_key_cap)}


def history_op(session: SyncSession, limit: int | None = None,
               peer_id: str | None = None) -> dict[str, Any]:
    if peer_id is None:
        _peer, peer_id, _err = resolve_peer(session)
        peer_id = peer_id or "hub"
    rows = session.engine.history(
        peer_id,
        limit=session.cfg.history_limit if limit is None else limit)
    return {"ok": True, "peer_id": peer_id, "history": rows,
            "count": len(rows)}


def gc_op(session: SyncSession, *, apply: bool = False) -> dict[str, Any]:
    report = session.store.gc_tombstones(
        session.cfg.tombstone_grace_s, apply=apply)
    return {"ok": True, **report,
            "grace_days": session.cfg.tombstone_grace_days}


def digest_op(session: SyncSession, *, peer_db: str = "",
              hub_url: str = "", hub: bool = False) -> dict[str, Any]:
    """Local digest, plus peer digest + key diff when a peer resolves."""
    out: dict[str, Any] = {"ok": True, "digest": session.store.digest(),
                           "keys": session.store.count()}
    peer, peer_id, error = resolve_peer(
        session, peer_db=peer_db, hub_url=hub_url, hub=hub)
    if peer is None:
        out["peer_error"] = error
        return out
    out["peer_id"] = peer_id
    try:
        peer_store = getattr(peer, "store", None)
        if peer_store is None:
            # Remote peer: materialise its records into a scratch
            # store so digest/diff compare like with like.
            from ..storage.db import Database

            peer_store = SyncStore(Database(":memory:"),
                                   device_id="peer")
            try:
                records = peer.fetch_since_seq(0)
            except NotImplementedError:
                records = peer.fetch_since(0.0)
            for rec in records:
                peer_store.apply(rec)
        out["peer_digest"] = peer_store.digest()
        out["converged"] = out["peer_digest"] == out["digest"]
        out["diff"] = session.store.diff_keys(peer_store)
    except Exception as exc:  # noqa: BLE001
        out["peer_error"] = str(exc)
    return out


def peer_info_op(session: SyncSession, *, peer_db: str = "",
                 hub_url: str = "", hub: bool = False,
                 ping: bool = True) -> dict[str, Any]:
    peer, peer_id, error = resolve_peer(
        session, peer_db=peer_db, hub_url=hub_url, hub=hub)
    if peer is None:
        return {"ok": False, **_not_configured(error)}
    out: dict[str, Any] = {"ok": True, "peer_id": peer_id,
                           "kind": type(peer).__name__}
    if hasattr(peer, "describe"):
        out["describe"] = peer.describe()
    if hasattr(peer, "stats"):
        out["stats"] = peer.stats
    if ping:
        try:
            out["ping"] = bool(peer.ping())
        except Exception as exc:  # noqa: BLE001 - ping reports, not raises
            out["ping"] = False
            out["ping_error"] = str(exc)
    return out


# ── namespace operations ─────────────────────────────────────────────

def _ns_set(session: SyncSession):
    return load_set(session.store, session.device_id)


def ns_op(session: SyncSession, sub: str, *, name: str = "",
          key: str = "", value: Any = None, kind: str = "map",
          amount: int = 1, item_id: str = "", peer_db: str = "",
          hub_url: str = "", hub: bool = False) -> dict[str, Any]:
    """One namespace verb. ``sub``: list|create|get|put|append|incr|
    merge|conflicts|resolve|delete."""
    if not isinstance(sub, str):
        return {"ok": False, "error": "ns verb must be a string"}
    if isinstance(amount, bool) or not isinstance(amount, int):
        return {"ok": False, "error": "amount must be an integer"}
    sub = (sub or "list").strip().lower()
    nset = _ns_set(session)
    if sub == "list":
        return {"ok": True, "namespaces": [
            {"name": n, "kind": nset.get(n).kind,
             "value": nset.get(n).value(),
             "open_conflicts": len(nset.get(n).open_conflicts())}
            for n in nset.names()]}
    if sub == "create":
        if not name:
            return {"ok": False, "error": "ns create needs a name"}
        if kind not in NAMESPACE_TYPES:
            return {"ok": False,
                    "error": f"unknown namespace type {kind!r}; "
                             f"expected {NAMESPACE_TYPES}"}
        existing = nset.get(name)
        if existing is not None:
            if existing.kind != kind:
                return {"ok": False,
                        "error": f"namespace {name!r} already exists as "
                                 f"{existing.kind!r}, not {kind!r}"}
            return {"ok": True, "name": name, "kind": kind,
                    "already": True}
        ns = nset.get_or_create(name, kind)
        save_namespace(session.store, ns)
        return {"ok": True, "name": name, "kind": kind, "created": True}
    if sub == "delete":
        if nset.get(name) is None:
            return {"ok": False, "error": f"no such namespace: {name}"}
        rec = session.store.delete(ns_key(name))
        return {"ok": True, "name": name, "deleted": True,
                "seq": rec.seq,
                "note": "tombstone replicates on next push; a peer "
                        "that edits it later can resurrect it"}
    if sub == "merge":
        peer, peer_id, error = resolve_peer(
            session, peer_db=peer_db, hub_url=hub_url, hub=hub)
        if peer is None:
            return {"ok": False, **_not_configured(error)}
        try:
            peer_store = getattr(peer, "store", None)
            peer_set = (load_set(peer_store, "peer")
                        if peer_store is not None
                        else load_set_from_peer(peer, "peer"))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        new = merge_peer_namespaces(nset, peer_set, session.store)
        return {"ok": True, "peer_id": peer_id,
                "merged": peer_set.names(),
                "new_conflicts": [c.to_dict() for c in new]}
    if sub == "conflicts":
        if name:
            ns = nset.get(name)
            if ns is None:
                return {"ok": False, "error": f"no such namespace: {name}"}
            open_cs = ns.open_conflicts()
        else:
            open_cs = [c for n in nset.names()
                       for c in nset.get(n).open_conflicts()]
        return {"ok": True,
                "conflicts": [c.to_dict() for c in open_cs],
                "count": len(open_cs)}
    ns = nset.get(name)
    if ns is None:
        return {"ok": False, "error": f"no such namespace: {name}"}
    try:
        if sub == "get":
            return {"ok": True, "name": name, "kind": ns.kind,
                    "value": ns.value()}
        if sub == "put":
            if not key:
                return {"ok": False, "error": "ns put needs a key"}
            ns.put(key, value)
            save_namespace(session.store, ns)
            return {"ok": True, "name": name, "key": key, "value": value}
        if sub == "append":
            iid = ns.append(value, item_id=item_id)
            save_namespace(session.store, ns)
            return {"ok": True, "name": name, "item_id": iid,
                    "value": ns.value()}
        if sub == "incr":
            total = ns.increment(amount)
            save_namespace(session.store, ns)
            return {"ok": True, "name": name, "total": total}
        if sub == "resolve":
            record = ns.resolve(key, value)
            save_namespace(session.store, ns)
            return {"ok": True, "name": name, "key": key,
                    "resolved_to": record["resolved_to"]}
    except (TypeError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": f"unknown ns verb: {sub}"}


# ── chat rendering ───────────────────────────────────────────────────

def _btn(label: str, command: str):
    """A button pair, or None when the callback would overflow
    Telegram's byte budget (the copyable command in text still works)."""
    if len(command.encode("utf-8")) > 44:
        return None
    return (label, command)


def _rows(pairs: list) -> list:
    from ..social.chat.tgbot_buttons import HOME_BUTTON

    clean = [p for p in pairs if p]
    rows = [clean[i:i + 2] for i in range(0, len(clean), 2)]
    rows.append([HOME_BUTTON])
    return rows


def _card(title: str, lines: list[str], commands: list[str],
          buttons: list):
    from ..social.chat.tgbot_buttons import actionable

    body = [f"╭─ 🔄 {title}"]
    body += [f"│ {line}" if line else "│" for line in lines]
    if commands:
        body.append("│")
        body += [f"│ `{cmd}`" for cmd in commands]
    body.append("╰─")
    return actionable("\n".join(body), _rows(buttons))


def _main_buttons() -> list:
    return [
        _btn("📊 Status", "/sync status"), _btn("🔑 Keys", "/sync keys"),
        _btn("⬆️ Push", "/sync push"), _btn("⬇️ Pull", "/sync pull"),
        _btn("👀 Preview", "/sync preview"),
        _btn("🕘 History", "/sync history"),
        _btn("🗂 Namespaces", "/sync ns list"),
        _btn("📤 Publish", "/sync publish"),
        _btn("📥 Apply", "/sync apply"), _btn("♾ Auto", "/sync auto"),
        _btn("❓ Help", "/sync help"),
    ]


def _json_text(value: Any, cfg: SyncConfig) -> str:
    text = json.dumps(value, indent=2, default=str, ensure_ascii=False)
    cap = cfg.value_display
    if cap and len(text) > cap:
        text = (text[:cap] + f"\n… (+{len(text) - cap} chars; "
                "NM_SYNC_VALUE_DISPLAY=0 shows all)")
    return text


def _parse_value(text: str) -> Any:
    """JSON when it parses, else the bare string."""
    text = (text or "").strip()
    if not text:
        return ""
    try:
        return json.loads(text)
    except ValueError:
        return text


def _extract_flags(words: list[str]) -> tuple[list[str], dict[str, Any]]:
    opts: dict[str, Any] = {"peer_db": "", "hub_url": "", "hub": False}
    rest: list[str] = []
    i = 0
    while i < len(words):
        word = words[i]
        if word == "--peer-db" and i + 1 < len(words):
            opts["peer_db"] = words[i + 1]
            i += 2
        elif word == "--hub-url" and i + 1 < len(words):
            opts["hub_url"] = words[i + 1]
            i += 2
        elif word == "--hub":
            opts["hub"] = True
            i += 1
        else:
            rest.append(word)
            i += 1
    return rest, opts


_HELP_LINES = [
    "Multi-device sync — HLC last-write-wins records + typed",
    "namespaces, replicated with the device hub (or a peer db).",
    "",
    "status · keys [all] · get <key> · put <key> <json>",
    "delete <key> · push · pull · both · preview [push|pull]",
    "history [n] · gc [apply] · digest · peer",
    "publish · apply — organ state ⇄ namespaces (preferences)",
    "ns list|create <name> [map|list|counter]|get <name>",
    "ns put <name> <key> <json> · ns append <name> <json>",
    "ns incr <name> [n] · ns merge · ns conflicts [name]",
    "ns resolve <name> <key> <json> · ns delete <name>",
    "auto [status|on|off] — live continuous sync",
    "Peer flags: --peer-db <path> · --hub · --hub-url <url>",
]


def control_sync(tail: str, *, context: Any, chat: Any = None) -> Any:
    """``/sync`` chat handler. Returns an ActionableMessage.

    Coordinator wiring: route the ``sync`` control verb here with
    the runtime context (owner-only, like /ticket).
    """
    try:
        session = build_session(context)
        return _control_sync(session, tail or "")
    except Exception as exc:  # noqa: BLE001 - chat never tracebacks
        _log.warning("/sync failed: %s", exc, exc_info=True)
        return _card("Sync", [f"✗ {exc}"], ["/sync status"],
                     _main_buttons())


def _control_sync(session: SyncSession, tail: str) -> Any:
    cfg = session.cfg
    words, opts = _extract_flags(tail.split())
    verb = words[0].lower() if words else "status"
    rest = words[1:]

    if verb in ("help", "?"):
        return _card("Sync · help", _HELP_LINES,
                     ["/sync status", "/sync push", "/sync pull",
                      "/sync ns list"], _main_buttons())

    if verb == "status":
        out = status_op(session)
        st = out["status"]
        lines = [
            f"device · {st['device_id']}",
            f"local · {st['local_keys']} keys"
            + (f" (+{st['tombstones']} tombstones)"
               if st["tombstones"] else ""),
            f"pending push · {st['pending_push']}",
            f"peer · {out['peer_id'] if out['peer_configured'] else '—'}"
            + ("" if out["peer_configured"]
               else f" ({out['peer_error']})"),
            f"namespaces · {', '.join(out['namespaces']) or '—'}",
            f"mode · {cfg.mode}"
            + (f" ({cfg.job_spec})" if cfg.mode == "interval" else ""),
        ]
        last = st.get("last_run")
        lines.append(
            f"last sync · ↑{last['pushed']} ↓{last['pulled']} "
            f"{'✓' if last['ok'] else '✗ ' + last['error']}"
            if last else "last sync · never")
        return _card("Sync · status", lines,
                     ["/sync push", "/sync pull", "/sync preview"],
                     _main_buttons())

    if verb == "keys":
        keys = session.store.keys()
        show_all = bool(rest and rest[0].lower() == "all")
        cap = 0 if show_all else cfg.keys_display
        shown = keys if not cap else keys[:cap]
        lines = [f"{len(keys)} key(s) on this device"] + \
            [f"• {k}" for k in shown]
        if len(shown) < len(keys):
            lines.append(f"… +{len(keys) - len(shown)} more — "
                         "`/sync keys all`")
        buttons = [_btn(f"🔑 {k}", f"/sync get {k}") for k in shown]
        buttons += [_btn("📊 Status", "/sync status"),
                    _btn("🗂 Namespaces", "/sync ns list")]
        return _card("Sync · keys", lines,
                     ["/sync get <key>", "/sync put <key> <json>"],
                     buttons)

    if verb == "get":
        if not rest:
            return _card("Sync · get", ["usage: get <key>"],
                         ["/sync keys"], _main_buttons())
        rec = session.store.get(rest[0])
        if rec is None:
            return _card("Sync · get",
                         [f"no such key: {rest[0]}"],
                         ["/sync keys"], _main_buttons())
        lines = [f"{rec.key} · from {rec.device_id} · seq {rec.seq}",
                 *_json_text(rec.value, cfg).splitlines()]
        return _card("Sync · get", lines,
                     [f"/sync delete {rec.key}", "/sync keys"],
                     [_btn("🗑 Delete", f"/sync delete {rec.key}"),
                      _btn("🔑 Keys", "/sync keys")])

    if verb == "put":
        if len(rest) < 2:
            return _card("Sync · put",
                         ["usage: put <key> <json-object>"],
                         ['/sync put theme {"mode":"dark"}'],
                         _main_buttons())
        value = _parse_value(" ".join(rest[1:]))
        if not isinstance(value, dict):
            value = {"value": value}
        try:
            rec = session.store.put(rest[0], value)
        except ValueError as exc:
            return _card("Sync · put", [f"✗ {exc}"], ["/sync keys"],
                         _main_buttons())
        return _card("Sync · put",
                     [f"✓ {rec.key} saved (seq {rec.seq}) — "
                      "replicates on next push"],
                     ["/sync push", f"/sync get {rec.key}"],
                     [_btn("⬆️ Push", "/sync push"),
                      _btn("🔑 Keys", "/sync keys")])

    if verb == "delete":
        if not rest:
            return _card("Sync · delete", ["usage: delete <key>"],
                         ["/sync keys"], _main_buttons())
        rec = session.store.delete(rest[0])
        return _card("Sync · delete",
                     [f"✓ {rest[0]} tombstoned (seq {rec.seq}) — "
                      "the delete replicates on next push"],
                     ["/sync push", "/sync keys"],
                     [_btn("⬆️ Push", "/sync push"),
                      _btn("🔑 Keys", "/sync keys")])

    if verb in ("push", "pull", "both", "sync"):
        direction = "both" if verb == "sync" else verb
        out = run_sync(session, direction, **opts)
        if not out["ok"]:
            return _card(f"Sync · {direction}",
                         [f"✗ {out['error']}"],
                         ["/sync status", "/sync preview"],
                         _main_buttons())
        result = out["result"]
        lines = [f"✓ {direction} with {out['peer_id']}",
                 f"↑ {result['pushed']} pushed · "
                 f"↓ {result['pulled']} pulled · "
                 f"⑂ {result['conflicts_resolved']} conflicts · "
                 f"{result['duration_s']:.2f}s"]
        pub = out.get("publish") or {}
        if pub.get("changed"):
            lines.append(f"published {pub['changed']} organ change(s) "
                         "into namespaces first")
        app = out.get("apply") or {}
        if app.get("applied"):
            lines.append(f"applied {app['applied']} merged change(s) "
                         "back into organs")
        return _card(f"Sync · {direction}", lines,
                     ["/sync status", "/sync history",
                      "/sync ns conflicts"],
                     _main_buttons())

    if verb == "preview":
        direction = rest[0].lower() if rest else "both"
        if direction not in ("push", "pull", "both"):
            direction = "both"
        out = preview_op(session, direction, **opts)
        if not out["ok"]:
            return _card("Sync · preview", [f"✗ {out['error']}"],
                         ["/sync status"], _main_buttons())
        return _card("Sync · preview",
                     out["format"].splitlines(),
                     ["/sync push", "/sync pull"], _main_buttons())

    if verb == "history":
        limit = None
        if rest:
            try:
                limit = int(rest[0])
            except ValueError:
                limit = None
        out = history_op(session, limit=limit)
        lines = []
        for row in out["history"]:
            mark = "✓" if row["ok"] else "✗"
            lines.append(
                f"{mark} {row['direction']} {row['peer_id']} · "
                f"↑{row['pushed']} ↓{row['pulled']} "
                f"⑂{row['conflicts']} · {row['duration_s']:.2f}s"
                + (f" · {row['error']}" if row["error"] else ""))
        if not lines:
            lines = ["no sync runs recorded yet"]
        return _card("Sync · history", lines,
                     ["/sync status", "/sync history 0"],
                     _main_buttons())

    if verb == "gc":
        apply = bool(rest and rest[0].lower() == "apply")
        out = gc_op(session, apply=apply)
        lines = [
            f"tombstones · {out['tombstones_total']} "
            f"({out['eligible']} past the {out['grace_days']:g}-day grace)",
        ]
        if apply:
            lines.append(f"✓ reclaimed {out['deleted']}")
        else:
            lines.append("dry run — nothing deleted. GC only when "
                         "every peer syncs inside the grace period, "
                         "or a stale peer resurrects the key.")
        return _card("Sync · gc", lines,
                     ["/sync gc apply", "/sync status"],
                     [_btn("🧹 GC apply", "/sync gc apply"),
                      _btn("📊 Status", "/sync status")])

    if verb == "digest":
        out = digest_op(session, **opts)
        lines = [f"local · {out['digest'][:16]}… ({out['keys']} keys)"]
        if "peer_digest" in out:
            lines.append(f"{out['peer_id']} · "
                         f"{out['peer_digest'][:16]}…")
            lines.append("✓ converged" if out["converged"] else
                         "⑂ diverged — push/pull to converge")
            diff = out.get("diff") or {}
            for label in ("only_in_self", "only_in_other", "different"):
                if diff.get(label):
                    lines.append(f"{label} · "
                                 f"{', '.join(diff[label])}")
        elif out.get("peer_error"):
            lines.append(f"peer · {out['peer_error']}")
        return _card("Sync · digest", lines,
                     ["/sync both", "/sync preview"], _main_buttons())

    if verb == "peer":
        out = peer_info_op(session, **opts)
        if not out["ok"]:
            return _card("Sync · peer", [f"✗ {out['error']}"],
                         ["/sync status"], _main_buttons())
        lines = [f"{out['kind']} · {out['peer_id']}",
                 f"ping · {'✓' if out.get('ping') else '✗'}"
                 + (f" {out['ping_error']}" if out.get("ping_error")
                    else "")]
        for key_name, value in (out.get("describe") or {}).items():
            lines.append(f"{key_name} · {value}")
        for key_name, value in (out.get("stats") or {}).items():
            lines.append(f"{key_name} · {value}")
        return _card("Sync · peer", lines,
                     ["/sync push", "/sync pull"], _main_buttons())

    if verb in ("publish", "apply"):
        from . import producers

        fn = (producers.publish_from_context if verb == "publish"
              else producers.apply_to_context)
        out = fn(session.context, session.store, session.device_id)
        lines = []
        for name, report in (out.get("producers") or {}).items():
            if report.get("skipped"):
                lines.append(f"{name} · skipped — {report.get('reason')}")
            elif not report.get("ok"):
                lines.append(f"{name} · ✗ {report.get('reason')}")
            else:
                detail = " · ".join(
                    f"{k} {v}" for k, v in report.items() if k != "ok")
                lines.append(f"{name} · ✓ {detail}")
        return _card(f"Sync · {verb}", lines or ["no producers"],
                     ["/sync push" if verb == "publish" else "/sync pull",
                      "/sync ns list"], _main_buttons())

    if verb == "auto":
        from . import jobs

        sub = rest[0].lower() if rest else "status"
        if sub == "on":
            out = jobs.start_autosync(session.context, session.cfg)
        elif sub == "off":
            out = jobs.stop_autosync(session.context)
        else:
            out = jobs.autosync_stats(session.context)
        if not out.get("ok", True) and out.get("error"):
            lines = [f"✗ {out['error']}"]
        else:
            stats = out.get("stats") or out
            lines = [
                f"running · {'✓' if stats.get('running') else '—'}",
                f"peer · {stats.get('peer_id', '—')}",
                f"runs · {stats.get('runs', 0)} · "
                f"failures · {stats.get('consecutive_failures', 0)}",
                f"last · {stats.get('last_run_ago', 'never')}"
                + (f" · {stats['last_error']}"
                   if stats.get("last_error") else ""),
                f"interval · {stats.get('interval_s', cfg.autosync_interval_s):g}s"
                f" · mode {cfg.mode}",
            ]
        return _card("Sync · auto", lines,
                     ["/sync auto on", "/sync auto off"],
                     [_btn("▶️ Auto on", "/sync auto on"),
                      _btn("⏸ Auto off", "/sync auto off"),
                      _btn("📊 Status", "/sync status")])

    if verb == "ns":
        return _control_ns(session, rest, opts)

    return _card("Sync", [f"unknown verb: {verb}", *_HELP_LINES],
                 ["/sync help", "/sync status"], _main_buttons())


def _control_ns(session: SyncSession, words: list[str],
                opts: dict[str, Any]) -> Any:
    cfg = session.cfg
    sub = words[0].lower() if words else "list"
    rest = words[1:]
    name = rest[0] if rest else ""

    if sub == "list":
        out = ns_op(session, "list")
        lines = []
        buttons = []
        for entry in out["namespaces"]:
            value = json.dumps(entry["value"], default=str,
                               ensure_ascii=False)
            if cfg.value_display and len(value) > cfg.value_display:
                value = value[:cfg.value_display] + "…"
            lines.append(f"• {entry['name']} ({entry['kind']}) · {value}"
                         + (f" · ⚠ {entry['open_conflicts']} conflict(s)"
                            if entry["open_conflicts"] else ""))
            buttons.append(_btn(f"🗂 {entry['name']}",
                                f"/sync ns get {entry['name']}"))
        if not lines:
            lines = ["no namespaces yet — create one, or publish "
                     "organ state into the predefined ones"]
        buttons += [_btn("⚠ Conflicts", "/sync ns conflicts"),
                    _btn("📤 Publish", "/sync publish"),
                    _btn("📊 Status", "/sync status")]
        return _card("Sync · namespaces", lines,
                     ["/sync ns create <name> map",
                      "/sync ns put <name> <key> <json>",
                      "/sync ns conflicts"], buttons)

    if sub == "create":
        kind = "map"
        if len(rest) > 1:
            kind = rest[1].replace("--type", "").strip() or "map"
            if rest[1] == "--type" and len(rest) > 2:
                kind = rest[2]
        out = ns_op(session, "create", name=name, kind=kind)
        lines = ([f"✓ namespace {name} ({kind})"
                  + (" already existed" if out.get("already") else " created")]
                 if out["ok"] else [f"✗ {out['error']}"])
        return _card("Sync · ns create", lines,
                     ["/sync ns list", f"/sync ns get {name}"],
                     [_btn("🗂 Namespaces", "/sync ns list")])

    if sub == "get":
        out = ns_op(session, "get", name=name)
        if not out["ok"]:
            return _card("Sync · ns", [f"✗ {out['error']}"],
                         ["/sync ns list"], _main_buttons())
        lines = [f"{name} ({out['kind']})",
                 *_json_text(out["value"], cfg).splitlines()]
        return _card("Sync · ns get", lines,
                     [f"/sync ns conflicts {name}",
                      f"/sync ns delete {name}"],
                     [_btn("⚠ Conflicts", f"/sync ns conflicts {name}"),
                      _btn("🗂 Namespaces", "/sync ns list")])

    if sub == "put":
        if len(rest) < 3:
            return _card("Sync · ns put",
                         ["usage: ns put <name> <key> <json>"],
                         ["/sync ns list"], _main_buttons())
        out = ns_op(session, "put", name=name, key=rest[1],
                    value=_parse_value(" ".join(rest[2:])))
        lines = ([f"✓ {name}.{rest[1]} saved — replicates on push"]
                 if out["ok"] else [f"✗ {out['error']}"])
        return _card("Sync · ns put", lines,
                     [f"/sync ns get {name}", "/sync push"],
                     [_btn("⬆️ Push", "/sync push"),
                      _btn("🗂 Namespaces", "/sync ns list")])

    if sub == "append":
        if len(rest) < 2:
            return _card("Sync · ns append",
                         ["usage: ns append <name> <json>"],
                         ["/sync ns list"], _main_buttons())
        out = ns_op(session, "append", name=name,
                    value=_parse_value(" ".join(rest[1:])))
        lines = ([f"✓ appended {out['item_id']} to {name}"]
                 if out["ok"] else [f"✗ {out['error']}"])
        return _card("Sync · ns append", lines,
                     [f"/sync ns get {name}", "/sync push"],
                     [_btn("⬆️ Push", "/sync push"),
                      _btn("🗂 Namespaces", "/sync ns list")])

    if sub == "incr":
        amount = 1
        if len(rest) > 1:
            try:
                amount = int(rest[1])
            except ValueError:
                return _card("Sync · ns incr",
                             [f"amount must be an integer, got {rest[1]!r}"],
                             ["/sync ns list"], _main_buttons())
        out = ns_op(session, "incr", name=name, amount=amount)
        lines = ([f"✓ {name} = {out['total']}"]
                 if out["ok"] else [f"✗ {out['error']}"])
        return _card("Sync · ns incr", lines,
                     [f"/sync ns get {name}", "/sync push"],
                     [_btn("⬆️ Push", "/sync push"),
                      _btn("🗂 Namespaces", "/sync ns list")])

    if sub == "merge":
        out = ns_op(session, "merge", **opts)
        if not out["ok"]:
            return _card("Sync · ns merge", [f"✗ {out['error']}"],
                         ["/sync status"], _main_buttons())
        lines = [f"✓ merged {len(out['merged'])} namespace(s) from "
                 f"{out['peer_id']}: {', '.join(out['merged']) or '—'}"]
        for conflict in out["new_conflicts"]:
            lines.append(
                f"⚠ {conflict['namespace']}.{conflict['key']}: "
                f"{json.dumps(conflict['values'], default=str)} "
                f"(kept {json.dumps(conflict['resolved_to'], default=str)})")
        return _card("Sync · ns merge", lines,
                     ["/sync ns conflicts", "/sync ns list"],
                     [_btn("⚠ Conflicts", "/sync ns conflicts"),
                      _btn("🗂 Namespaces", "/sync ns list")])

    if sub == "conflicts":
        out = ns_op(session, "conflicts", name=name)
        if not out["ok"]:
            return _card("Sync · ns conflicts", [f"✗ {out['error']}"],
                         ["/sync ns list"], _main_buttons())
        lines = []
        for conflict in out["conflicts"]:
            lines.append(
                f"⚠ {conflict['namespace']} {conflict['kind']} "
                f"{conflict['key']}: "
                f"{json.dumps(conflict['values'], default=str)} "
                f"(kept {json.dumps(conflict['resolved_to'], default=str)})")
        if not lines:
            lines = ["✓ no open conflicts"]
        return _card("Sync · ns conflicts", lines,
                     ["/sync ns resolve <name> <key> <json>",
                      "/sync ns list"],
                     [_btn("🗂 Namespaces", "/sync ns list")])

    if sub == "resolve":
        if len(rest) < 3:
            return _card("Sync · ns resolve",
                         ["usage: ns resolve <name> <key> <json>"],
                         ["/sync ns conflicts"], _main_buttons())
        out = ns_op(session, "resolve", name=name, key=rest[1],
                    value=_parse_value(" ".join(rest[2:])))
        lines = ([f"✓ resolved {name}.{rest[1]} = "
                  f"{json.dumps(out['resolved_to'], default=str)}"]
                 if out["ok"] else [f"✗ {out['error']}"])
        return _card("Sync · ns resolve", lines,
                     ["/sync ns conflicts", "/sync push"],
                     [_btn("⚠ Conflicts", "/sync ns conflicts"),
                      _btn("⬆️ Push", "/sync push")])

    if sub == "delete":
        out = ns_op(session, "delete", name=name)
        lines = ([f"✓ namespace {name} tombstoned — {out['note']}"]
                 if out["ok"] else [f"✗ {out['error']}"])
        return _card("Sync · ns delete", lines,
                     ["/sync ns list", "/sync push"],
                     [_btn("🗂 Namespaces", "/sync ns list"),
                      _btn("⬆️ Push", "/sync push")])

    return _card("Sync · ns", [f"unknown ns verb: {sub}", *_HELP_LINES],
                 ["/sync ns list", "/sync help"], _main_buttons())
