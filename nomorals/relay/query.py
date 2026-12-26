"""Relay parity query: one validated composition for every surface.

Delegates to the relay department (parallel lanes, board/audit,
metrics, learning, QA), the engine (Discord ticket <-> GitHub issue
loop, exactly-once comments, pending-post queue) and the store
(durable ticket links). Catalog reads (status/home/actions/help/
specialists/states/verbs) create nothing and carry counts/names
only. Ticket content and every write are POST-only at the endpoint
and fail closed without tenant_id + owner_id: a ticket board names
reporters, repos and origin chats, so it never rides a query string
and never leaves unscoped. The existing ``/ticket`` chat verb and
``ticket_relay`` brain tool keep their shapes and delegate to the
same organ; no registered command/tool census moves here.

The store is pre-read read-only: a corrupt ticket store is named
unavailable and never emptied or quarantined by this surface (the
store organ's explicit quarantine recovery stays available to its
own callers), and a symlinked store is refused. Blank NM_HOME never
means the working directory. Validation runs before any store or
network touch; no path, supplied tenant/owner id, reporter id or
origin chat is echoed. GitHub not connected is named unavailable,
never a fabricated issue. No moral filtering, no artificial
limits: workers=0 is unlimited lanes sized to the work, capability
identical across profiles with only lane width adapting.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "states", "verbs", "board", "ticket", "audit", "metrics",
         "learning", "health", "qa")
WRITES = ("open", "open_many", "comment", "post_many", "close",
          "close_many", "sync", "refile", "pending", "command")
RELAY_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "states", "verbs")
_ALIASES = {"list": "board", "show": "ticket", "doctor": "qa",
            "flush": "pending", "file": "open"}
_FIELDS = {"text", "args", "ref", "refs", "repo", "title", "body",
           "reporter", "reporter_id", "origin_platform",
           "origin_chat", "origin_thread", "ticket_type", "labels",
           "tickets", "comments", "state", "tenant_id", "owner_id",
           "actor_id", "workers", "owner_lane", "stale_after_s",
           "limit", "offset", "root"}
_STR = {"text", "args", "ref", "repo", "title", "body", "reporter",
        "reporter_id", "origin_platform", "origin_chat",
        "origin_thread", "ticket_type", "state", "tenant_id",
        "owner_id", "actor_id", "root"}
_SCOPED = {"board", "ticket", "audit", "metrics", "learning",
           "health", "qa"} | set(WRITES)
_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
_REF_RE = re.compile(r"^(T-[A-Za-z0-9_-]+|#[0-9]+|"
                     r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+)$")
_TICKET_KEYS = {"repo", "title", "body", "reporter", "reporter_id",
                "origin_platform", "origin_chat", "origin_thread",
                "ticket_type", "labels", "ref"}
_HELP = ("Relay: Discord tickets filed as GitHub issues, both ways. "
         "'relay status' counts, 'ticket list' the board, "
         "'ticket open <owner/repo> | <title>' files one, "
         "'ticket sync' pulls issue comments/state back, "
         "'ticket pending' flushes queued posts.")


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower().replace("-", "_")
    return _ALIASES.get(act, act)


def relay_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "relay", "error_kind": kind,
            "error": message, "provenance": "relay organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit], "total": len(items),
            "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, root: Any) -> Path | dict[str, Any]:
    if root is not None:
        if not isinstance(root, (str, os.PathLike)):
            return _err("bad_input", "root must be a path string")
        if not str(root).strip():
            return _err("bad_input", "root must not be blank")
        return Path(str(root).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    hp = getattr(settings, "home_path", None) if settings else None
    if hp is not None and not isinstance(hp, (str, os.PathLike)):
        return _err("bad_input", "home_path must be a path string")
    raw = str(hp).strip() if hp and str(hp).strip() else (
        (os.environ.get("NM_HOME") or "").strip()
        or (os.environ.get("NOMORALS_HOME") or "").strip()
        or "~/.nomorals")
    return Path(raw).expanduser()


def _str_list(value: Any, name: str) -> list[str] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)) \
            or any(not isinstance(v, str) for v in value):
        return _err("bad_input", f"{name} must be a list of strings")
    return [v.strip() for v in value if v.strip()]


def _check_ticket(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return _err("bad_input", "tickets must be a list of objects")
    unknown = sorted(set(item) - _TICKET_KEYS)
    if unknown:
        return _err("bad_input",
                    f"unknown ticket field(s): {', '.join(unknown)}")
    for key in _TICKET_KEYS - {"labels"}:
        if item.get(key) is not None \
                and not isinstance(item.get(key), str):
            return _err("bad_input", f"ticket {key} must be a string")
    labels = _str_list(item.get("labels"), "labels")
    if isinstance(labels, dict):
        return labels
    repo = (item.get("repo") or "").strip()
    if not _REPO_RE.match(repo):
        return _err("bad_input", "ticket repo must look like owner/name")
    if not (item.get("title") or "").strip():
        return _err("bad_input", "ticket title must not be blank")
    return None


def _precheck_store(home: Path) -> dict[str, Any] | None:
    """Read-only store gate; absent is empty, corrupt is named.

    Runs before the store object exists, so this surface never
    triggers the store's quarantine-and-empty recovery.
    """
    store_dir = home / "relay"
    store_path = store_dir / "tickets.json"
    for candidate in (home, store_dir, store_path):
        if candidate.is_symlink():
            return _err("refused", "relay store must not be a symlink")
    if not store_path.exists():
        return None
    try:
        raw = json.loads(store_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _err("unavailable",
                    "relay ticket store is damaged; refusing to "
                    "empty it")
    if isinstance(raw, list):
        return None
    if isinstance(raw, dict) and isinstance(raw.get("tickets"), list):
        return None
    return _err("unavailable",
                "relay ticket store is damaged; refusing to empty it")


def _ticket_view(link: Any) -> dict[str, Any]:
    return {"ref": link.ref, "repo": link.repo,
            "issue_number": link.issue_number,
            "issue_url": link.issue_url, "title": link.title,
            "reporter": link.reporter, "state": link.state,
            "last_issue_state": link.last_issue_state,
            "comments_seen": link.last_comment_count,
            "pending_posts": len(link.pending_posts),
            "failures": len(link.failures),
            "created_at": link.created_at,
            "last_synced_at": link.last_synced_at}


def _batch_view(results: list) -> list[dict[str, Any]]:
    items = []
    for result in results:
        if not isinstance(result, dict):
            items.append({"ok": False})
            continue
        items.append({k: result.get(k) for k in
                      ("ok", "ref", "repo", "issue_number",
                       "issue_url", "comment_id", "already",
                       "refiled_from", "synced", "posted",
                       "delivered", "remaining")
                      if k in result})
    return items


def relay_query(action: Any = "status", *, context: Any = None,
                **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in RELAY_QUERY_ACTIONS:
        return _err("bad_input", "unknown relay action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input", f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("limit", "offset", "workers", "stale_after_s"):
        if kw.get(key) is not None and (isinstance(kw[key], bool)
                                        or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    owner_lane = kw.get("owner_lane")
    if owner_lane is not None and not isinstance(owner_lane, bool):
        return _err("bad_input", "owner_lane must be a boolean")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    # workers=0 is unlimited, kept; negative likewise owner-unlimited.
    stale_after_s = kw.pop("stale_after_s", None)
    if stale_after_s is not None and stale_after_s < 0:
        return _err("bad_input", "stale_after_s must be at least 0")
    # stale_after_s=0 means never stale, kept (owner call).

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    ref = s("ref")
    repo, title, body = s("repo"), s("title"), s("body")
    reporter, reporter_id = s("reporter"), s("reporter_id")
    origin_platform = s("origin_platform") or "discord"
    origin_chat, origin_thread = s("origin_chat"), s("origin_thread")
    ticket_type = s("ticket_type") or None
    state = s("state").lower()
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    owner_lane = bool(kw.pop("owner_lane", None))
    labels = _str_list(kw.pop("labels", None), "labels")
    if isinstance(labels, dict):
        return labels
    refs = _str_list(kw.pop("refs", None), "refs")
    if isinstance(refs, dict):
        return refs
    tickets_raw = kw.pop("tickets", None)
    comments_raw = kw.pop("comments", None)

    if act == "command":
        lowered = text.lower().strip()
        for prefix in ("relay ", "ticket ", "/ticket "):
            if lowered.startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        rest = rest.strip()
        mapping = {"status": "status", "help": "help",
                   "list": "board", "board": "board",
                   "audit": "audit", "health": "health",
                   "qa": "qa", "doctor": "qa"}
        if verb in mapping and not rest:
            act = mapping[verb]
        elif verb == "status" and rest:
            act, ref = "ticket", rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a relay command")

    # Validate everything before touching any store or network.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input", f"{act} needs tenant_id and owner_id")
    for label, value in (("tenant_id", tenant_id), ("owner_id", owner_id)):
        if value and (len(value) > 256
                      or any(c in value for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    from .store import TICKET_STATES
    if state and state not in TICKET_STATES:
        return _err("bad_input",
                    "state must be open, closed or failed")
    if ref and not _REF_RE.match(ref):
        return _err("bad_input", "ref is not a valid ticket ref")
    for one in refs:
        if not _REF_RE.match(one):
            return _err("bad_input", "refs must be valid ticket refs")
    if act == "open":
        if not _REPO_RE.match(repo):
            return _err("bad_input", "repo must look like owner/name")
        if not title:
            return _err("bad_input", "open needs a title")
    if act in ("ticket", "comment", "close") and not ref:
        return _err("bad_input", f"{act} needs ref")
    if act == "comment" and not text:
        return _err("bad_input", "comment needs text")
    tickets: list[dict[str, Any]] = []
    if act == "open_many":
        if isinstance(tickets_raw, (str, dict)) \
                or not isinstance(tickets_raw, (list, tuple)) \
                or not tickets_raw:
            return _err("bad_input",
                        "tickets must be a non-empty list of objects")
        for item in tickets_raw:
            problem = _check_ticket(item)
            if problem:
                return problem
            tickets.append({
                "repo": item["repo"].strip(),
                "title": item["title"].strip(),
                "body": (item.get("body") or "").strip(),
                "reporter": (item.get("reporter") or "").strip(),
                "reporter_id": (item.get("reporter_id") or "").strip(),
                "origin_platform":
                    (item.get("origin_platform") or "").strip()
                    or "discord",
                "origin_chat": (item.get("origin_chat") or "").strip(),
                "origin_thread":
                    (item.get("origin_thread") or "").strip(),
                "ticket_type":
                    (item.get("ticket_type") or "").strip() or None,
                "labels": _str_list(item.get("labels"), "labels"),
                "ref": (item.get("ref") or "").strip() or None})
    comments: list[dict[str, Any]] = []
    if act == "post_many":
        if isinstance(comments_raw, (str, dict)) \
                or not isinstance(comments_raw, (list, tuple)) \
                or not comments_raw:
            return _err("bad_input",
                        "comments must be a non-empty list of objects")
        for item in comments_raw:
            if not isinstance(item, dict):
                return _err("bad_input",
                            "comments must be a list of objects")
            unknown_c = sorted(set(item) - {"ref", "text", "author"})
            if unknown_c:
                return _err("bad_input",
                            "unknown comment field(s): "
                            f"{', '.join(unknown_c)}")
            for key in ("ref", "text", "author"):
                if item.get(key) is not None \
                        and not isinstance(item.get(key), str):
                    return _err("bad_input",
                                f"comment {key} must be a string")
            cref = (item.get("ref") or "").strip()
            if not _REF_RE.match(cref):
                return _err("bad_input",
                            "comment ref is not a valid ticket ref")
            if not (item.get("text") or "").strip():
                return _err("bad_input", "comment text must not be blank")
            comments.append({"ref": cref,
                             "text": item["text"].strip(),
                             "author":
                                 (item.get("author") or "").strip()})
    if act == "close_many" and not refs:
        return _err("bad_input", "close_many needs refs")

    home = _home(context, kw.pop("root", None))
    if isinstance(home, dict):
        return home
    base = {"ok": True, "department": "relay", "action": act,
            "provenance": "relay organ"}
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in RELAY_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["ticket list", "relay status",
                             "python -m nomorals.relay status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        from .department import SPECIALISTS
        items = [{"name": k, **v} for k, v in SPECIALISTS.items()]
        return {**base, **_page(items, limit, offset)}
    if act == "states":
        items = [{"state": name} for name in TICKET_STATES]
        return {**base, **_page(items, limit, offset)}
    if act == "verbs":
        from .surface import VERBS
        items = [{"verb": verb} for verb in VERBS]
        return {**base, **_page(items, limit, offset)}
    problem = _precheck_store(home)
    if problem:
        return problem
    from .store import TicketRelayStore
    store = TicketRelayStore(home / "relay" / "tickets.json")
    try:
        if act in ("status", "home"):
            from .department import SPECIALISTS, board_stats, \
                resolve_workers
            board = board_stats(store)
            return {**base, "stats": {
                "tickets": board["tickets"],
                "by_state": board["by_state"],
                "pending_posts": board["pending_posts"],
                "failures": board["failures"],
                "specialists": len(SPECIALISTS),
                "lanes": resolve_workers(workers),
                "profile": "capability identical across profiles; "
                           "only lane width adapts; workers=0 "
                           "unlimited",
                "verification": "catalog counts only; live "
                                "Discord/GitHub relay is not "
                                "claimed here"}}
        if act == "board":
            links = store.list_all(state=state or None)
            items = [_ticket_view(link) for link in links]
            return {**base, **_page(items, limit, offset),
                    "reply": _board_reply(links)}
        if act == "ticket":
            from .surface import lookup_ticket
            link = lookup_ticket(store, ref)
            if link is None:
                return _err("not_found", "no such ticket")
            return {**base, "ticket": _ticket_view(link)}
        if act == "audit":
            from .department import audit_store
            audit = audit_store(
                store,
                stale_after_s=7200.0 if stale_after_s is None
                else float(stale_after_s))
            return {**base, "audit": {
                "ok": bool(audit["ok"]),
                "tickets": audit["tickets"],
                "duplicate_refs": audit["duplicate_refs"],
                "duplicate_issues": audit["duplicate_issues"],
                "failed": audit["failed"],
                "open_without_issue": audit["open_without_issue"],
                "pending_posts": audit["pending_posts"],
                "stale_open": audit["stale_open"],
                "degraded": bool(audit["degraded"])}}
        if act == "metrics":
            from .department import metrics
            report = metrics()
            return {**base, "metrics": {
                "calls": report.get("calls", 0),
                "failures": report.get("failures", 0),
                "actions": sorted(report.get("actions") or {})}}
        if act == "learning":
            from .department import learning_stats
            stats = learning_stats()
            return {**base, "learning": {
                "shared_known": bool(stats.get("shared")),
                "evolution_targets": len(
                    stats.get("evolution_targets") or []),
                "local_calls": (stats.get("local") or {}).get("calls", 0)}}
        if act == "health":
            from .department import audit_store, board_stats
            board = board_stats(store)
            audit = audit_store(store)
            return {**base, "health": {
                "ok": bool(audit["ok"]),
                "tickets": board["tickets"],
                "by_state": board["by_state"],
                "pending_posts": board["pending_posts"],
                "failures": board["failures"],
                "degraded": bool(audit["degraded"])}}
        if act == "qa":
            from .department import qa_self_check
            verdict = qa_self_check()
            checks = verdict.get("checks") or []
            return {**base, "qa": {
                "ok": bool(verdict.get("ok")),
                "checks": len(checks),
                "failed": [c.get("check") for c in checks
                           if not c.get("ok")]}}
        # Writes: engine required, GitHub honestly named if absent.
        from . import github as relay_github
        from .surface import build_engine, lookup_ticket
        engine = build_engine(context)
        if engine is None and act == "pending":
            # Flushing queued posts needs a sender, not GitHub.
            from .relay import RelayEngine
            from .surface import _send_fn
            engine = RelayEngine(None, send=_send_fn(context))
        if engine is None:
            return _err("unavailable",
                        relay_github.github_not_connected_reason())
        if act == "open":
            out = engine.open_ticket(
                store, repo=repo, title=title, body=body,
                reporter=reporter, reporter_id=reporter_id,
                origin_platform=origin_platform,
                origin_chat=origin_chat, origin_thread=origin_thread,
                ticket_type=ticket_type, labels=labels)
            return _single(base, out, "ticket filed")
        if act == "open_many":
            from .department import open_many
            results = open_many(engine, store, tickets,
                                workers=workers, owner=owner_lane)
            items = _batch_view(results)
            return {**base, **_page(items, limit, offset),
                    "filed": sum(1 for i in items if i.get("ok"))}
        if act == "comment":
            link = lookup_ticket(store, ref)
            if link is None:
                return _err("not_found", "no such ticket")
            out = engine.post_comment(store, link.ref,
                                      author=reporter, text=text)
            return _single(base, out, "comment posted")
        if act == "post_many":
            from .department import post_many
            results = post_many(engine, store, comments,
                                workers=workers, owner=owner_lane)
            items = _batch_view(results)
            return {**base, **_page(items, limit, offset),
                    "posted": sum(1 for i in items if i.get("ok"))}
        if act == "close":
            link = lookup_ticket(store, ref)
            if link is None:
                return _err("not_found", "no such ticket")
            out = engine.close_ticket(store, link.ref, by=reporter)
            return _single(base, out, "ticket closed")
        if act == "close_many":
            from .department import close_many
            results = close_many(engine, store, refs, by=reporter,
                                 workers=workers, owner=owner_lane)
            items = _batch_view(results)
            return {**base, **_page(items, limit, offset),
                    "closed": sum(1 for i in items if i.get("ok"))}
        if act == "sync":
            from .department import sync_many
            if ref:
                link = lookup_ticket(store, ref)
                if link is None:
                    return _err("not_found", "no such ticket")
                wanted: list[str] | None = [link.ref]
            elif refs:
                wanted = refs
            else:
                wanted = None
            out = sync_many(engine, store, wanted, workers=workers,
                            owner=owner_lane)
            return {**base, "synced": out.get("synced", 0),
                    "failed": out.get("failed", 0),
                    "posted": out.get("posted", 0),
                    "items": _batch_view(out.get("results") or []),
                    "reply": "Sync done; new issue comments post "
                             "back exactly once."}
        if act == "refile":
            from .department import refile_failed
            results = refile_failed(engine, store, workers=workers,
                                    owner=owner_lane)
            items = _batch_view(results)
            return {**base, **_page(items, limit, offset),
                    "refiled": sum(1 for i in items if i.get("ok"))}
        if act == "pending":
            if ref:
                link = lookup_ticket(store, ref)
                if link is None:
                    return _err("not_found", "no such ticket")
                out = engine.deliver_pending(store, link.ref)
                return {**base, "ref": link.ref,
                        "delivered": out.get("delivered", 0),
                        "remaining": out.get("remaining", 0),
                        "reply": "Queued posts flushed in order; "
                                 "any remaining stay queued."}
            from .department import deliver_pending_many
            out = deliver_pending_many(engine, store,
                                       workers=workers,
                                       owner=owner_lane)
            return {**base, "tickets": out.get("tickets", 0),
                    "delivered": out.get("delivered", 0),
                    "remaining": out.get("remaining", 0),
                    "reply": "Queued posts flushed in order; any "
                             "remaining stay queued."}
    except OSError:
        return _err("unavailable", "relay store is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed raw
        return _err("upstream",
                    f"relay organ failed ({type(exc).__name__})")
    return _err("bad_input", "unknown relay action")


def _single(base: dict[str, Any], out: dict[str, Any],
            reply: str) -> dict[str, Any]:
    if not out.get("ok"):
        reason = str(out.get("reason") or "")
        if "no ticket" in reason:
            return _err("not_found", "no such ticket")
        if "never filed" in reason:
            return _err("refused",
                        "ticket was never filed; refile it first")
        return _err("upstream",
                    "relay upstream refused; the ticket link and "
                    "failure stay on record")
    return {**base,
            **{k: out.get(k) for k in
               ("ref", "repo", "issue_number", "issue_url",
                "comment_id", "already") if k in out},
            "reply": reply}


def _board_reply(links: list) -> str:
    if not links:
        return "No tickets on record yet."
    lines = [f"Tickets ({len(links)}):"]
    for link in links:
        issue = (f"{link.repo}#{link.issue_number}"
                 if link.issue_number else f"{link.repo} (not filed)")
        lines.append(f"- {link.ref} · {issue} · {link.state} · "
                     f"{link.title or '(no title)'}")
    return "\n".join(lines)


def format_relay_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Relay: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Relay {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("ref") or item.get("name")
                         or item.get("state") or item.get("verb")
                         or item.get("action") or "ticket")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Relay: {stats['tickets']} ticket(s), "
                f"{stats['pending_posts']} pending post(s), "
                f"{stats['specialists']} specialists")
    return f"Relay {act}: ok"


__all__ = ["GET_READS", "READS", "RELAY_QUERY_ACTIONS", "WRITES",
           "format_relay_query", "relay_is_write", "relay_query"]
