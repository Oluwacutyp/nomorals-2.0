"""Wave 227 parity composition: ``museum_query``.

The museum organ (one browsable census over every system —
shelves of cards, human-name search, zip/unzip a card into the
museum store, book companions and cite, department health)
behind one composed query: status/home/actions/shelves/census/
shelf/search/show/companions/cite/health reads (paged, creating
nothing) and zip/unzip/attach/detach writes (POST-only, so a
note never rides a query string).  The brain tools
(``museum_census``/``museum_find``/``museum_library``), the
``nm museum`` CLI and the ``/museum`` chat board delegate to
this same query, legacy shapes kept at those surfaces.

Validation runs before the museum is touched; garbage types,
bare-string char-splits, ``"false"`` truthiness and falsy-zero
laundering (limit 0 widening to every card) refuse by name,
and a field that does not belong to an action is named, never
silently ignored.  A missing home/store reads as an empty
museum and creates nothing; a symlinked museum store is
refused; a corrupt companions store is quarantined by the
organ and named in the answer, never silently emptied; an
ambiguous id prefix is named as ambiguous, never folded into
not-found; no caller-sent text, filesystem path or shelf-error
detail is echoed back in an error.  Owner-context only, like
every museum surface: the census is the owner's holdings.
"""
from __future__ import annotations

import os
import re
from datetime import date as _date
from pathlib import Path
from typing import Any

__all__ = ["MUSEUM_QUERY_ACTIONS", "museum_is_write",
           "museum_query", "format_museum_query"]

MUSEUM_QUERY_ACTIONS = (
    "status", "home", "actions", "shelves", "census", "shelf",
    "search", "show", "companions", "cite", "health",
    "zip", "unzip", "attach", "detach")
_MQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "list": "census",
               "all": "census", "hall": "shelves",
               "find": "show", "open": "show"}
_MQ_WRITE_ACTIONS = frozenset(("zip", "unzip", "attach", "detach"))
_MQ_SOURCE = (
    "Devon museum organ (nomorals.museum — one census over "
    "every system's cards, provenance each card's own shelf/"
    "exhibitor; owner-context only)")
_MQ_FIELDS = {
    "query": ("actions", "search"),
    "shelf": ("census", "shelf", "search"),
    "kind": ("search",),
    "date": ("search",),
    "ref": ("show", "zip", "unzip", "attach", "detach"),
    "slug": ("attach", "detach", "companions", "cite"),
    "note": ("attach",),
    "dest_name": ("zip", "unzip"),
}
_MQ_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def museum_is_write(action: Any) -> bool:
    """True when the action writes the museum store (POST-only)."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _MQ_ALIASES.get(act, act) in _MQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, os.PathLike)) \
                and str(home).strip():
            return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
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


def _resolve_root(context: Any, home: Any, root: Any) -> Path:
    """Explicit root > NM_MUSEUM_ROOT > <home>/museum."""
    if isinstance(root, (str, os.PathLike)) and str(root).strip():
        return Path(os.path.expanduser(os.fspath(root).strip()))
    env = (os.environ.get("NM_MUSEUM_ROOT") or "").strip()
    if env:
        return Path(os.path.expanduser(env))
    return Path(_resolve_home(context, home)) / "museum"


def _mq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _MQ_SOURCE, **extra}
    out["reply"] = format_museum_query(out)
    return out


def _mq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _clean_errors(errors: Any) -> dict[str, str]:
    """Shelf failures named by shelf, detail never echoed (an
    exhibitor's exception can carry paths/secrets)."""
    if not isinstance(errors, dict):
        return {}
    return {str(name): "shelf failed — named here, detail in "
            "the museum failure ledger" for name in errors}


def _default_museum(context: Any, home: Any, root: Any) -> Any:
    """Home-rooted museum for endpoint/direct callers: downloads,
    workspace archives and the museum store — the shelves a home
    alone proves.  Richer surfaces pass their constructed
    museum (library/characters/vault/…) through the seam."""
    from .core import Museum

    base = Path(_resolve_home(context, home))
    return Museum(
        downloads_root=base / "data" / "downloads",
        archives_root=base / "workspace" / "archives",
        museum_root=_resolve_root(context, home, root))


def _store_symlink_refusal(museum: Any, context: Any, home: Any,
                           root: Any) -> str | None:
    store = getattr(museum, "museum_root", None) if museum else None
    store = Path(store) if store else _resolve_root(context, home, root)
    for candidate in (store, store / "zips", store / "unpacked",
                      store / "companions.json"):
        if candidate.is_symlink():
            return ("museum store is a symlink — refused, "
                    "nothing read or written through it")
    return None


def _resolve_ref(cards: list, ref: str):
    """(card, matches): exact id, else unique prefix; ambiguous
    is counted, never folded into not-found."""
    for card in cards:
        if isinstance(card, dict) and card.get("id") == ref:
            return card, 1
    prefixed = [c for c in cards if isinstance(c, dict)
                and str(c.get("id") or "").startswith(ref)]
    if len(prefixed) == 1:
        return prefixed[0], 1
    return None, len(prefixed)


def museum_query(action: str = "status", *, query: Any = "",
                 shelf: Any = None, kind: Any = None,
                 date: Any = None, ref: Any = None,
                 slug: Any = None, note: Any = None,
                 dest_name: Any = None, limit: Any = 20,
                 offset: Any = 0, home: Any = None,
                 root: Any = None, context: Any = None,
                 museum: Any = None) -> dict[str, Any]:
    """Compose the museum organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the museum is touched; reads
    create nothing; zip/unzip/attach/detach are the writes
    (POST-only).  ``museum`` is the internal seam for surfaces
    that construct the rich census (brain/chat/CLI); endpoint
    and direct callers pass home/root/context instead."""
    if action is not None and not isinstance(action, str):
        return _mq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _MQ_ALIASES.get(raw, raw)
    if action not in MUSEUM_QUERY_ACTIONS:
        return _mq_err(
            "unknown museum action — "
            + " | ".join(MUSEUM_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _mq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _mq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for fname, val in (("home", home), ("root", root)):
        if val is not None and (not isinstance(
                val, (str, os.PathLike)) or not str(val).strip()):
            return _mq_err(f"{fname} must be a non-blank path",
                           action=action)
    supplied = {"query": query, "shelf": shelf, "kind": kind,
                "date": date, "ref": ref, "slug": slug,
                "note": note, "dest_name": dest_name}
    for fname, allowed in _MQ_FIELDS.items():
        value = supplied[fname]
        if value is None:
            continue
        if not isinstance(value, str):
            return _mq_err(f"{fname} must be a string",
                           action=action)
        if value.strip() and action not in allowed:
            return _mq_err(
                f"{fname} does not belong to museum {action}",
                action=action)
    query = (query or "").strip()
    shelf = (shelf or "").strip().lower()
    kind = (kind or "").strip().lower()
    date = (date or "").strip()
    ref = (ref or "").strip()
    slug = (slug or "").strip()
    note = (note or "").strip()
    dest_name = (dest_name or "").strip()
    if date:
        if not _MQ_DATE_RE.match(date):
            return _mq_err("date must be YYYY-MM-DD", action=action)
        try:
            _date.fromisoformat(date)
        except ValueError:
            return _mq_err("date must be a real calendar date",
                           action=action)
    if action == "search" and not (query or kind or date or shelf):
        return _mq_err(
            "search needs words, a kind, a date or a shelf",
            action=action)
    if action == "shelf" and not shelf:
        return _mq_err("shelf needs a shelf name", action=action)
    if action in ("show", "zip", "unzip") and not ref:
        return _mq_err(f"{action} needs a card ref", action=action)
    if action in ("companions", "cite") and not slug:
        return _mq_err(f"{action} needs a book slug", action=action)
    if action in ("attach", "detach") and not (slug and ref):
        return _mq_err(
            f"{action} needs a book slug and a card ref",
            action=action)

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _MQ_SOURCE, **extra}
        out["reply"] = format_museum_query(out)
        return out

    if action == "home":
        store = _resolve_root(context, home, root)
        return base(home=_resolve_home(context, home),
                    store_exists=store.is_dir()
                    and not store.is_symlink(),
                    store="museum/", companions_exists=(
                        store / "companions.json").is_file())
    if action == "actions":
        needle = query.lower()
        rows = [{"name": act, "write": act in _MQ_WRITE_ACTIONS}
                for act in MUSEUM_QUERY_ACTIONS if needle in act]
        page, paging = _mq_page(rows, limit, offset)
        return base(catalogue=page, post_only=sorted(
            _MQ_WRITE_ACTIONS), **paging)

    try:
        refusal = _store_symlink_refusal(museum, context, home, root)
        if refusal:
            return _mq_err(refusal, kind="refused", action=action)
        mus = museum if museum is not None else _default_museum(
            context, home, root)

        def recovery() -> dict[str, Any]:
            notes = list(getattr(mus, "_companions_recovery", [])
                         or [])
            return ({"companions_recovery": notes,
                     "degraded": True} if notes else {})

        if action == "health":
            from .department import museum_health

            report = museum_health(mus)
            # Roots/failure messages can carry paths — health
            # here names exhibitors and status, never locations.
            report.pop("roots", None)
            ledger = report.get("failure_ledger") or {}
            report["failure_ledger"] = {
                "total": ledger.get("total", 0)}
            for key in ("failure_ledger_error", "museum_error",
                        "index_error"):
                if key in report:
                    report[key] = "named in the failure ledger"
            return base(health=report,
                        status_text=report.get("status"),
                        **recovery())
        if action in ("companions", "cite", "attach", "detach"):
            # Load first so a corrupt store is quarantined+named
            # on this answer, never silently emptied.
            mus._load_companions()
        if action == "companions":
            rows = mus.companions_for_book(slug)
            page, paging = _mq_page(rows, limit, offset)
            return base(book=slug, companions=page, rows=page,
                        **paging, **recovery())
        if action == "cite":
            cited = mus.cite(slug)
            arts = cited.get("artifacts") or []
            page, paging = _mq_page(arts, limit, offset)
            return base(book=slug, artifacts=page, rows=page,
                        missing=cited.get("missing") or [],
                        cited_count=cited.get("count", 0),
                        **paging, **recovery())
        if action == "attach":
            entry = mus.attach_companion(slug, ref, note=note)
            return base(entry=entry, **entry, **recovery())
        if action == "detach":
            entry = mus.detach_companion(slug, ref)
            return base(entry=entry, **entry, **recovery())

        census = mus.census()
        cards = [c for c in (census.get("artifacts") or [])
                 if isinstance(c, dict)]
        by_shelf = dict(census.get("by_shelf") or {})
        errors = _clean_errors(census.get("errors"))
        if action == "status":
            return base(
                status={"cards": len(cards),
                        "shelves": len(by_shelf),
                        "by_shelf": by_shelf,
                        "shelf_errors": sorted(errors),
                        "ready": True},
                cards=len(cards), by_shelf=by_shelf,
                errors=errors, **recovery())
        if action == "shelves":
            rows = [{"shelf": name, "count": by_shelf[name]}
                    for name in sorted(by_shelf)]
            page, paging = _mq_page(rows, limit, offset)
            return base(shelves=page, rows=page, by_shelf=by_shelf,
                        errors=errors, **paging)
        if action in ("census", "shelf"):
            wanted = shelf
            if wanted and wanted not in by_shelf:
                known = ", ".join(sorted(by_shelf))
                return _mq_err(
                    "no such shelf in the museum"
                    + (f" — shelves: {known}" if known
                       else " — the museum is empty"),
                    kind="not_found", action=action,
                    unknown_shelf=True, shelf=wanted,
                    by_shelf=by_shelf, errors=errors,
                    artifacts=[], card_text=(
                        "no such shelf in the museum"
                        + (f" — shelves: {known}" if known
                           else " — the museum is empty")))
            rows = [c for c in cards
                    if not wanted or c.get("shelf") == wanted]
            page, paging = _mq_page(rows, limit, offset)
            sub = {"artifacts": page,
                   "by_shelf": ({wanted: len(rows)} if wanted
                                else by_shelf),
                   "count": len(rows), "errors": errors}
            return base(artifacts=page, rows=page,
                        by_shelf=sub["by_shelf"],
                        census_count=len(rows), errors=errors,
                        shelf=wanted or None,
                        card_text=mus.render(
                            {**sub, "artifacts": rows}),
                        **paging)
        if action == "search":
            found = mus.search(query, kind=kind, date=date,
                               census=census)
            rows = [c for c in (found.get("artifacts") or [])
                    if not shelf or c.get("shelf") == shelf]
            page, paging = _mq_page(rows, limit, offset)
            return base(artifacts=page, rows=page,
                        museum_cards=page,
                        by_shelf=dict(found.get("by_shelf") or {}),
                        census_count=len(rows), errors=errors,
                        card_text=(mus.render({
                            "artifacts": rows,
                            "by_shelf": found.get("by_shelf") or {},
                            "count": len(rows), "errors": {}})
                            if rows else
                            "no artifacts match in the museum"),
                        **paging)
        if action == "show":
            card, matches = _resolve_ref(cards, ref)
            if card is None and matches > 1:
                return _mq_err(
                    f"ambiguous card ref — {matches} cards share "
                    "that prefix; use the full id",
                    kind="refused", action=action,
                    ambiguous=True, matches=matches, card=None)
            if card is None:
                return _mq_err(
                    "no single card matches — /museum lists them, "
                    "use the full id",
                    kind="not_found", action=action, card=None)
            return base(card=card)
        if action in ("zip", "unzip"):
            card, matches = _resolve_ref(cards, ref)
            if card is None and matches > 1:
                return _mq_err(
                    f"ambiguous card ref — {matches} cards share "
                    "that prefix; use the full id",
                    kind="refused", action=action,
                    ambiguous=True, matches=matches)
            if card is None:
                return _mq_err(
                    "no single card matches — /museum lists them, "
                    "use the full id",
                    kind="not_found", action=action)
            fn = mus.zip_card if action == "zip" else mus.unzip_card
            entry = fn(card["id"], dest_name, census=census)
            return base(entry=entry, **entry)
    except ValueError as exc:
        return _mq_err(_sanitize_value_error(str(exc)),
                       kind=_value_error_kind(str(exc)),
                       action=action)
    except OSError:
        return _mq_err(
            "museum store is damaged or unwritable — named "
            "here, never silently emptied",
            kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _mq_err("museum failed", kind="upstream",
                       action=action)
    return _mq_err("museum failed", kind="upstream", action=action)


def _value_error_kind(message: str) -> str:
    if "no book" in message or "is not a companion" in message:
        return "not_found"
    if "no single card" in message:
        return "not_found"
    return "refused"


def _sanitize_value_error(message: str) -> str:
    """Organ refusals in words, caller text/paths never echoed."""
    if "no single card" in message:
        return ("no single card matches — /museum lists them, "
                "use the full id")
    if "exhibit-only" in message:
        return ("that's exhibit-only — it has no file to pack "
                "(exhibit cards point at their owning store, "
                "they never ship it)")
    if "saved artifacts pack" in message:
        return ("saved artifacts pack through their own store — "
                "/artifact export bundles it, /artifact send "
                "sends it")
    if "is gone from the museum" in message:
        return ("the file for that card is gone from the "
                "museum — nothing left to pack")
    if "not a zip archive" in message:
        return ("that's not a zip archive — museum unzip "
                "handles .zip; nm zip extract handles the rest")
    if "no book" in message:
        return ("no such book in the library — ingest it "
                "first, then attach its companions")
    if "is not a companion" in message:
        return "that card is not a companion of that book"
    if "no store root" in message:
        return ("museum has no store root — this write needs "
                "a museum root to write into")
    if "symlink" in message:
        return ("museum store is a symlink — refused, "
                "nothing read or written through it")
    if "caps" in message or "refusing to" in message:
        return ("refusing — the archive trips the museum "
                "caps (owner-tunable NM_MUSEUM_ZIP_MAX_FILES / "
                "NM_MUSEUM_ZIP_MAX_BYTES, 0 = unlimited)")
    if "every file entry" in message:
        return ("unzip refused: every file entry was an "
                "unsafe path; nothing could be extracted")
    if "attach needs" in message:
        return ("attach needs a book slug and an artifact id "
                "— /museum attach <slug> <id> [note]")
    return "museum refused that — see /museum help"


_USAGE = [
    "status · shelves · census · shelf <name> · search <words>",
    "show <id> · companions <slug> · cite <slug> · health",
    "zip <id> · unzip <id> · attach <slug> <id> [note] · "
    "detach <slug> <id>",
]


def format_museum_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces."""
    if not isinstance(out, dict):
        return "museum: no result"
    if not out.get("ok"):
        return f"🏛️ museum: {out.get('error') or 'museum failed'}"
    action = out.get("action", "")
    if action == "status":
        st = out.get("status") or {}
        shelves = ", ".join(
            f"{k}: {v}" for k, v in sorted(
                (st.get("by_shelf") or {}).items()))
        text = (f"🏛️ Museum — {st.get('cards', 0)} artifact(s)"
                + (f" ({shelves})" if shelves else " — empty"))
        if st.get("shelf_errors"):
            text += ("\n  ⚠️ shelf failed: "
                     + ", ".join(st["shelf_errors"]))
        return text
    if action == "home":
        return f"museum home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return ("🏛️ museum verbs:\n  " + "\n  ".join(_USAGE)
                + f"\nactions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "shelves":
        rows = out.get("rows", [])
        if not rows:
            return ("🏛️ Museum — empty. Ingest a book, grow a "
                    "character, or land a build and its cards "
                    "land here")
        lines = [f"🏛️ Museum — {sum(r['count'] for r in rows)}"
                 " artifact(s)"]
        lines += [f"  {r['shelf']}: {r['count']}" for r in rows]
        return "\n".join(lines)
    if action in ("census", "shelf", "search"):
        return str(out.get("card_text") or "museum is empty")
    if action == "show":
        card = out.get("card") or {}
        return (f"[{card.get('id')}] {card.get('title')} — "
                f"{card.get('kind')} · {card.get('shelf')}")
    if action == "companions":
        rows = out.get("rows", [])
        if not rows:
            return f"{out.get('book')} has no companion artifacts yet"
        lines = [f"companions of {out.get('book')}:"]
        for comp in rows:
            card = comp.get("card") or {}
            mark = ("missing from the museum" if comp.get("missing")
                    else card.get("title", comp.get("artifact")))
            lines.append(f"  {comp.get('artifact')} — {mark}"
                         + (f" — {comp['note']}"
                            if comp.get("note") else ""))
        return "\n".join(lines)
    if action == "cite":
        arts = out.get("artifacts", [])
        missing = out.get("missing", [])
        if not arts and not missing:
            return f"{out.get('book')} cites no artifacts yet"
        lines = [f"{out.get('book')} cites:"]
        lines += [f"  [{c.get('id')}] {c.get('title')} — "
                  f"{c.get('kind')}" for c in arts]
        lines += [f"  {ref} — missing from the museum"
                  for ref in missing]
        return "\n".join(lines)
    if action == "health":
        return f"🏛️ museum health: {out.get('status_text') or 'ok'}"
    if action == "zip":
        return (f"zipped {out.get('title')} [{out.get('card')}] — "
                f"{out.get('files')} file(s) → {out.get('zip')}")
    if action == "unzip":
        text = (f"unzipped {out.get('card')} — "
                f"{out.get('files')} file(s) → "
                f"{out.get('destination')}")
        if out.get("skipped_count"):
            text += (f" ({out['skipped_count']} unsafe member(s) "
                     "skipped)")
        return text
    if action == "attach":
        text = f"attached {out.get('artifact')} to {out.get('book')}"
        if out.get("note"):
            text += f" — {out['note']}"
        return text
    if action == "detach":
        return (f"detached {out.get('artifact')} from "
                f"{out.get('book')}")
    return "museum: done"
