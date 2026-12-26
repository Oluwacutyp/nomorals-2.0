"""Wave 223 parity composition: ``life_query``.

The life organ (the owner's private, append-only life archive over
``<home>/data/life.sqlite`` — events with source/kind/provenance
intact, owner-only, deliberately no delete) behind one composed
query: status/home/actions/list/show/search/kinds/sources reads
(paged, creating nothing) and add (POST-only, so event text and
provenance never ride a query string).  The brain tool, ``nm life``
CLI and ``/life`` chat verb delegate to this same query, legacy
plain-words shapes kept.

Validation runs before the store is touched; garbage types, a
bare-string field, ``"false"`` truthiness and falsy-zero laundering
(limit 0 widening to every event, ts 0 dropped to now) all refuse
or are honoured exactly, and a field that does not belong to an
action is named, never silently ignored.  A corrupt store is named
in status and quarantined by name on the next add, never silently
emptied; garbage rows are dropped and counted; a symlinked store
is refused; search ``%``/``_`` are literal, never wildcards; no
filesystem path is echoed outside the explicit ``home`` read, and
event text/query the caller sent is never echoed back in an error.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .service import LifeService, LifeStoreUnavailable, parse_life_ts

__all__ = ["LIFE_QUERY_ACTIONS", "format_life_query", "life_is_write",
           "life_query"]

LIFE_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "show", "search",
    "kinds", "sources", "add")
_LQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "timeline": "list",
               "events": "list", "event": "show", "get": "show",
               "record": "add"}
_LQ_WRITE_ACTIONS = frozenset(("add",))
_LQ_SOURCE = (
    "Devon life organ (nomorals.life — the owner's private "
    "append-only life archive under data/life.sqlite, provenance "
    "the owner's own recorded events; owner-only, no delete)")
# Field relevance: a field outside its actions is refused by name.
_LQ_FIELDS = {
    "query": ("actions", "list", "search", "kinds", "sources"),
    "kind": ("list", "add"),
    "source": ("list", "add"),
    "text": ("add",),
    "provenance": ("add",),
    "event_id": ("show",),
}
_LQ_TEXT_FIELDS = ("query", "kind", "source", "text", "provenance",
                   "event_id")


def life_is_write(action: Any) -> bool:
    """True when the action writes the archive (POST-only)."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _LQ_ALIASES.get(act, act) in _LQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None),
                       getattr(settings, "workspace_dir", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, os.PathLike)) \
                and str(home).strip():
            return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then the legacy NOMORALS_HOME, then ~/.nomorals —
    never the cwd."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _lq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _LQ_SOURCE, **extra}
    out["reply"] = format_life_query(out)
    return out


def _lq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def life_query(action: str = "status", *, query: Any = "",
               kind: Any = None, source: Any = None,
               text: Any = None, provenance: Any = None,
               event_id: Any = None, date: Any = None,
               ts: Any = None, private: Any = None,
               limit: Any = 20, offset: Any = 0,
               home: Any = None, context: Any = None,
               service: Any = None) -> dict[str, Any]:
    """Compose the life organ exactly.  ``limit``/``offset`` page
    every list with count/total/has_more and no repeat or skip.
    Validation runs before the store is touched; reads create
    nothing; add is the one write (POST-only).  ``service`` is the
    internal seam for a caller that already holds a LifeService;
    surfaces pass home/context instead."""
    if action is not None and not isinstance(action, str):
        return _lq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _LQ_ALIASES.get(raw, raw)
    if action not in LIFE_QUERY_ACTIONS:
        return _lq_err(
            "unknown life action — "
            + " | ".join(LIFE_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _lq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        # limit 0 refuses; it never widens to every event.
        return _lq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _lq_err("home must be a non-blank path", action=action)
    supplied = {"query": query, "kind": kind, "source": source,
                "text": text, "provenance": provenance,
                "event_id": event_id}
    for fname in _LQ_TEXT_FIELDS:
        value = supplied[fname]
        if value is None:
            continue
        if not isinstance(value, str):
            return _lq_err(f"{fname} must be a string",
                           action=action)
        if value.strip() and action not in _LQ_FIELDS[fname]:
            return _lq_err(
                f"{fname} does not belong to life {action}",
                action=action)
    query = (query or "").strip()
    kind = (kind or "").strip()
    source = (source or "").strip()
    text = (text or "").strip()
    provenance = provenance or ""
    event_id = (event_id or "").strip()
    # date/ts/private belong to add only; ts=0/date=0 are real.
    when = None
    if date is not None or ts is not None:
        if action != "add":
            return _lq_err(
                f"{'date' if date is not None else 'ts'} does not "
                f"belong to life {action}", action=action)
        try:
            parsed_date = parse_life_ts(date)
            parsed_ts = parse_life_ts(ts)
        except ValueError as exc:
            return _lq_err(str(exc), action=action)
        if parsed_date is not None and parsed_ts is not None \
                and parsed_date != parsed_ts:
            return _lq_err("date and ts disagree", action=action)
        when = parsed_ts if parsed_ts is not None else parsed_date
    if private is not None:
        if action != "add":
            return _lq_err(
                f"private does not belong to life {action}",
                action=action)
        if not isinstance(private, bool):
            # "false"/0/1 is not a boolean.
            return _lq_err("private must be a boolean",
                           action=action)
    if action == "search" and not query:
        return _lq_err("search needs a query", action=action)
    if action == "show" and not event_id:
        return _lq_err("show needs an event_id", action=action)
    if action == "add" and not text:
        return _lq_err("add needs text", action=action)
    resolved_home = _resolve_home(context, home)
    needle = query.lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _LQ_SOURCE, **extra}
        out["reply"] = format_life_query(out)
        return out

    try:
        if action == "home":
            store = Path(resolved_home) / "data" / "life.sqlite"
            return base(
                home=resolved_home,
                home_exists=Path(resolved_home).is_dir(),
                store_name="data/life.sqlite",
                store_exists=store.is_file()
                and not store.is_symlink())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _LQ_WRITE_ACTIONS}
                    for act in LIFE_QUERY_ACTIONS
                    if needle in act]
            page, paging = _lq_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _LQ_WRITE_ACTIONS), **paging)
        svc = service if service is not None else LifeService(
            home=resolved_home)
        own = service is None
        try:
            if action == "status":
                status = svc.status()
                if status.get("store_symlink"):
                    return _lq_err(
                        "life store is a symlink — refused",
                        kind="refused", action=action)
                return base(
                    status=status, total=status["total"],
                    by_kind=status["by_kind"],
                    by_source=status["by_source"],
                    newest=status["newest"],
                    oldest=status["oldest"],
                    append_only=True, config=status["config"],
                    store=status["store"],
                    store_exists=status["store_exists"],
                    store_corrupt=status["store_corrupt"],
                    dropped_rows=status["dropped_rows"],
                    quarantined=status["quarantined"])
            if action == "list":
                rows = svc.events(kind=kind or None,
                                  source=source or None,
                                  query=query)
                page, paging = _lq_page(rows, limit, offset)
                return base(events=page, kind=kind or None,
                            **paging,
                            store_corrupt=bool(svc.store_corrupt),
                            dropped_rows=int(svc.dropped_rows))
            if action == "search":
                rows = svc.search_all(query)
                page, paging = _lq_page(rows, limit, offset)
                return base(events=page, **paging,
                            store_corrupt=bool(svc.store_corrupt),
                            dropped_rows=int(svc.dropped_rows))
            if action in ("kinds", "sources"):
                rows_all = svc.events()
                counts: dict[str, int] = {}
                field = "kind" if action == "kinds" else "source"
                for row in rows_all:
                    name = str(row.get(field, ""))
                    counts[name] = counts.get(name, 0) + 1
                rows = [{"name": name, "events": count}
                        for name, count in sorted(
                            counts.items(),
                            key=lambda kv: (-kv[1], kv[0]))
                        if needle in name.lower()]
                page, paging = _lq_page(rows, limit, offset)
                return base(**{action: page}, **paging,
                            store_corrupt=bool(svc.store_corrupt),
                            dropped_rows=int(svc.dropped_rows))
            if action == "show":
                event = svc.resolve(event_id)
                return base(event=event,
                            store_corrupt=bool(svc.store_corrupt),
                            dropped_rows=int(svc.dropped_rows))
            # add — the one write; the organ validates before
            # mutating and quarantines a damaged store by name.
            event = svc.add(
                text, kind=kind, source=source,
                provenance=provenance, ts=when,
                private=True if private is None else private)
            return base(event=event,
                        store_corrupt=bool(svc.store_corrupt),
                        dropped_rows=int(svc.dropped_rows),
                        quarantined=svc.quarantined_name)
        finally:
            if own:
                svc.close()
    except LookupError:
        return _lq_err("no such life event — /life list shows ids",
                       kind="not_found", action=action)
    except PermissionError:
        return _lq_err("life store is a symlink — refused",
                       kind="refused", action=action)
    except LifeStoreUnavailable:
        return _lq_err(
            "life store is damaged — named here and quarantined "
            "by name on the next add, never silently emptied",
            kind="unavailable", action=action)
    except ValueError as exc:
        # Organ refusals (ambiguous prefix) are refused, with the
        # organ's path-free, content-free message.
        return _lq_err(str(exc)[:400] or "life refused",
                       kind="refused", action=action)
    except OSError:
        return _lq_err("the life store could not be written",
                       kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _lq_err("life failed", kind="upstream",
                       action=action)


def _event_line(event: dict[str, Any]) -> str:
    line = (f"  {event.get('date', '')} — {event.get('kind', '')} — "
            f"{event.get('text', '')}")
    if event.get("source"):
        line += f" (source: {event['source']}"
        if event.get("provenance"):
            line += f", provenance: {event['provenance']}"
        line += ")"
    line += f" [{event.get('id', '')}]"
    return line


def _damaged_line(out: dict[str, Any]) -> str | None:
    if out.get("store_corrupt"):
        return ("store: damaged — named here and quarantined by "
                "name on the next add, never silently emptied.")
    if out.get("dropped_rows"):
        return (f"store: {out['dropped_rows']} damaged row(s) "
                "dropped and counted, never invented.")
    return None


def format_life_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces (legacy
    shapes kept)."""
    if not isinstance(out, dict):
        return "life: no result"
    if not out.get("ok"):
        return str(out.get("error") or "life failed")
    action = out.get("action", "")
    damaged = _damaged_line(out)
    if action == "status":
        if out.get("total") is None:
            lines = ["life archive — store damaged, named here "
                     "and quarantined by name on the next add, "
                     "never silently emptied."]
        else:
            kinds = ", ".join(
                f"{k}×{v}" for k, v in
                sorted((out.get("by_kind") or {}).items())) or "—"
            lines = [
                f"life events: {out['total']} · kinds: {kinds} · "
                f"span: {out.get('oldest') or '—'} → "
                f"{out.get('newest') or '—'} (append-only)"]
            if damaged:
                lines.append(damaged)
        return "\n".join(lines)
    if action == "home":
        return f"life home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return (f"life actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action in ("kinds", "sources"):
        rows = out.get(action, [])
        if not rows:
            return f"no life {action} yet."
        lines = [f"life {action} ({out.get('count', 0)} of "
                 f"{out.get('total', 0)}):"]
        lines += [f"  {r['name']}×{r['events']}" for r in rows]
        return "\n".join(lines)
    if action == "list":
        rows = out.get("events", [])
        if not rows:
            return ("no events yet — /life add <kind> | <text> "
                    "records one.")
        count, total = out.get("count", 0), out.get("total", 0)
        head = (f"life events ({count} of {total}"
                if count < total else f"life events ({total}")
        if out.get("kind"):
            head += f" — {out['kind']}"
        lines = [head + "):"]
        lines += [_event_line(e) for e in rows]
        if damaged:
            lines.append(damaged)
        return "\n".join(lines)
    if action == "search":
        rows = out.get("events", [])
        if not rows:
            return "no events matching."
        count, total = out.get("count", 0), out.get("total", 0)
        head = (f"matches ({count} of {total}):"
                if count < total else f"matches ({total}):")
        lines = [head]
        lines += [_event_line(e) for e in rows]
        if damaged:
            lines.append(damaged)
        return "\n".join(lines)
    if action == "show":
        return _event_line(out.get("event") or {}).strip()
    if action == "add":
        event = out.get("event") or {}
        line = f"recorded: {event.get('id')} — {event.get('kind')}"
        if out.get("quarantined"):
            line += (f"\nstore: damaged bytes quarantined as "
                     f"{out['quarantined']}, never emptied.")
        return line
    return "life: done"
