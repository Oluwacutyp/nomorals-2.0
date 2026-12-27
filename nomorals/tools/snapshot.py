"""Snapshot tool: the Archive.ph rung for the brain.

"Snapshot this page" over the snapshot organ — not a standalone
fetcher. The organ (:mod:`nomorals.browser.snapshot`) owns the
capture, the seed sources, the hashes, the store and the prune;
this module is only the surface between the brain and the organ.

The receipt is the point: every capture answers with its content
hash and render hash, and ``action=cite`` hands the brain the
snapshot's text plus its "as captured on <date>" line, so a
research answer can cite her own capture when the live page has
since changed — the snapshot text registers into a
:class:`~nomorals.research.citations.CitationManager` exactly
like any other source.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..browser.snapshot import (
    SnapshotStore,
    capture,
    cite_line,
    format_snapshot_reply,
    prune,
    seed,
    set_retention,
    snapshot_text,
    verify,
)
from ..core.policy import Capability

__all__ = ["register", "snapshot_query", "format_snapshot_query",
           "SNAPSHOT_QUERY_ACTIONS"]


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def _store_of(context: Any) -> SnapshotStore:
    home = _home_of(context)
    return SnapshotStore(home) if home else SnapshotStore()


def _find(store: SnapshotStore, ref: str) -> Any | None:
    ref = (ref or "").strip()
    if not ref:
        return None
    snap = store.get(ref)
    if snap is not None:
        return snap
    if ref.startswith(("http://", "https://")):
        return store.find_by_url(ref)
    for candidate in store.list():
        if candidate.id.startswith(ref):
            return candidate
    return None


def register(registry: Any) -> None:
    """Attach the ``snapshot`` tool."""
    context = registry.context

    @registry.register(
        "snapshot",
        description=(
            "Snapshot a web page as it rendered and keep the receipt: "
            "action=capture takes url=<page> and saves the rendered DOM "
            "+ asset bundle + screenshot into her own store, answering "
            "with the content hash and render hash. action=seed takes "
            "url=<page> and source=wayback | archive.ph and records a "
            "page she did not capture herself as a reference copy "
            "(labelled, never sole evidence). action=show takes "
            "id=<snapshot id or URL> and returns the receipt; "
            "action=cite takes id=<snapshot id> and returns the "
            "snapshot text plus its 'as captured on <date>' line for "
            "research citations. action=list lists saved snapshots; "
            "action=verify takes id=<snapshot id> and re-hashes the "
            "stored files; action=prune drops snapshots older than "
            "days=<n> (default: her retention setting); action=status "
            "reports how many snapshots she holds, how much disk they "
            "use, and the retention setting. action=retention takes "
            "days=<n> and sets how long snapshots are kept."
        ),
        capability=Capability.NET_BROWSER,
        parameters={"action": "str — capture|seed|show|cite|list|verify|prune|status|retention"},
        result_protocol="dict_ok",
    )
    def _snapshot_tool(**kwargs: Any) -> dict[str, Any]:
        action = str(kwargs.get("action", "capture") or "capture").lower()
        store = _store_of(context)
        if action == "capture":
            url = str(kwargs.get("url", "") or "").strip()
            if not url:
                return {"ok": False,
                        "error": "capture needs url=<page>"}
            try:
                snap = capture(url, store=store)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "snapshot": snap.to_dict(),
                    "receipt": format_snapshot_reply(snap),
                    "cite": cite_line(snap)}
        if action == "seed":
            url = str(kwargs.get("url", "") or "").strip()
            source = str(kwargs.get("source", "") or "").strip()
            if not url or not source:
                return {"ok": False,
                        "error": "seed needs url=<page> and "
                                 "source=wayback | archive.ph"}
            try:
                snap = seed(url, source=source, store=store)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "snapshot": snap.to_dict(),
                    "receipt": format_snapshot_reply(snap),
                    "cite": cite_line(snap)}
        if action == "show":
            snap = _find(store, str(kwargs.get("id", "") or ""))
            if snap is None:
                return {"ok": False,
                        "error": "no snapshot matches that id or URL"}
            return {"ok": True, "snapshot": snap.to_dict(),
                    "receipt": format_snapshot_reply(snap),
                    "cite": cite_line(snap)}
        if action == "cite":
            snap = _find(store, str(kwargs.get("id", "") or ""))
            if snap is None:
                return {"ok": False,
                        "error": "no snapshot matches that id or URL"}
            dom_path = Path(snap.dom_path)
            text = (snapshot_text(dom_path.read_text(
                        encoding="utf-8", errors="replace"))
                    if dom_path.is_file() else "")
            return {"ok": True, "id": snap.id, "url": snap.url,
                    "cite": cite_line(snap), "text": text}
        if action == "list":
            rows = []
            for snap in store.list():
                rows.append({
                    "id": snap.id, "url": snap.url,
                    "captured_iso": snap.captured_iso,
                    "kind": snap.kind, "source": snap.source,
                    "rendered": snap.rendered,
                    "content_hash": snap.content_hash[:16] + "…",
                    "assets": sum(1 for a in snap.assets
                                  if a.get("ok")),
                    "assets_missing": sum(
                        1 for a in snap.assets if not a.get("ok")),
                })
            return {"ok": True, "snapshots": rows,
                    "count": len(rows),
                    "retention_days": store.retention_days}
        if action == "verify":
            return verify(store, str(kwargs.get("id", "") or ""))
        if action == "prune":
            raw_days = kwargs.get("days")
            days = None
            if raw_days is not None:
                try:
                    days = int(raw_days)
                except (TypeError, ValueError):
                    return {"ok": False,
                            "error": "prune days=<n> must be a number"}
            return prune(store, older_than_days=days)
        if action == "retention":
            raw_days = kwargs.get("days")
            try:
                days = int(raw_days)
            except (TypeError, ValueError):
                return {"ok": False,
                        "error": "retention needs days=<n>"}
            try:
                return set_retention(store, days)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
        if action == "status":
            total_bytes = 0
            for snap in store.list():
                snap_dir = store.snapshot_dir(snap.id)
                if snap_dir.is_dir():
                    total_bytes += sum(
                        p.stat().st_size for p in snap_dir.rglob("*")
                        if p.is_file())
            return {"ok": True, "count": len(store.list()),
                    "bytes": total_bytes,
                    "retention_days": store.retention_days,
                    "store": str(store.path)}
        return {"ok": False,
                "error": "unknown action — capture | seed | show | "
                         "cite | list | verify | prune | retention | "
                         "status"}


# Wave 153: composed parity query over the snapshot organ.
SNAPSHOT_QUERY_ACTIONS = (
    "status", "home", "actions", "sources", "kinds", "list",
    "show", "cite", "verify", "capture", "seed", "prune",
    "retention")
_SNAPSHOT_CATALOGUE = (
    ("status", "count, bytes, retention, paged receipts"),
    ("home", "actions and provenance, no store touch"),
    ("actions", "paged action catalogue"),
    ("sources", "paged capture/seed sources"),
    ("kinds", "paged snapshot kinds"),
    ("list", "paged saved snapshots, filter kind/source"),
    ("show", "one receipt by id, prefix or URL, paged assets"),
    ("cite", "citation line plus paged captured text"),
    ("verify", "re-hash stored files against the receipt"),
    ("capture", "capture a page as rendered, receipt returned"),
    ("seed", "record a wayback/archive.ph reference copy"),
    ("prune", "drop snapshots older than retention/days"),
    ("retention", "set retention days (0 = keep forever)"),
)
_SNAPSHOT_SOURCES = (
    {"name": "devon-browser", "kind": "capture",
     "note": "her own rendered/raw capture, vantage named"},
    {"name": "wayback", "kind": "reference",
     "note": "third-party archive, never sole evidence"},
    {"name": "archive.ph", "kind": "reference",
     "note": "third-party archive, never sole evidence"},
)
_SNAPSHOT_KINDS = (
    {"name": "capture", "note": "captured by Devon herself"},
    {"name": "reference",
     "note": "seeded copy, labelled, never sole evidence"},
)


def _snap_err(kind: str, msg: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": msg, **extra}


def _snap_page(rows: list, limit: int, offset: int) -> dict[str, Any]:
    page = rows[offset:offset + limit]
    return {"count": len(page), "total": len(rows),
            "has_more": offset + len(page) < len(rows),
            "limit": limit, "offset": offset}


def _snap_row(snap: Any) -> dict[str, Any]:
    return {
        "id": snap.id, "url": snap.url, "title": snap.title,
        "captured_at": snap.captured_at,
        "captured_iso": snap.captured_iso, "kind": snap.kind,
        "source": snap.source, "rendered": snap.rendered,
        "render_reason": snap.render_reason,
        "content_hash": snap.content_hash,
        "render_hash": snap.render_hash, "vantage": snap.vantage,
        "assets": sum(1 for a in snap.assets if a.get("ok")),
        "assets_missing": sum(1 for a in snap.assets
                               if not a.get("ok")),
        "has_screenshot": bool(snap.screenshot_path),
    }


def snapshot_query(action: str = "status", *, context: Any = None,
                   home: str | None = None, store: Any = None,
                   fetcher: Any = None, renderer: Any = None,
                   url: str = "", source: str = "", ref: str = "",
                   kind: str = "", days: Any = None,
                   dry_run: Any = False, limit: Any = 20,
                   offset: Any = 0) -> dict[str, Any]:
    """Composed snapshot surface: one organ, every surface.

    Validation runs before any store/network touch. ``home``/
    ``actions``/``sources``/``kinds`` never create the store.
    Capture/seed delegate to the organ exactly — rendered vs raw
    and reference labelling stay the organ's honest receipt.
    """
    act = str(action or "status").strip().lower()
    if act not in SNAPSHOT_QUERY_ACTIONS:
        return _snap_err("bad_input",
                         f"unknown snapshot action {act!r}",
                         actions=list(SNAPSHOT_QUERY_ACTIONS))
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 1:
        return _snap_err("bad_input", "limit must be a positive int")
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        return _snap_err("bad_input", "offset must be a non-negative int")
    if not isinstance(dry_run, bool):
        return _snap_err("bad_input", "dry_run must be a boolean")
    for name, val in (("url", url), ("source", source),
                      ("ref", ref), ("kind", kind)):
        if not isinstance(val, str):
            return _snap_err("bad_input", f"{name} must be a string")
    url, source, ref, kind = (url.strip(), source.strip().lower(),
                              ref.strip(), kind.strip().lower())
    if kind and kind not in ("capture", "reference"):
        return _snap_err("bad_input",
                         "kind must be capture or reference")
    if source and act in ("list", "seed") and source not in (
            "devon-browser", "wayback", "archive.ph"):
        return _snap_err("bad_input", f"unknown source {source!r}")
    if act in ("capture", "seed"):
        if not url.startswith(("http://", "https://")):
            return _snap_err("bad_input",
                             f"{act} needs an http(s) url")
    if act == "seed" and source not in ("wayback", "archive.ph"):
        return _snap_err("bad_input",
                         "seed source is wayback or archive.ph")
    if act in ("show", "cite", "verify") and not ref:
        return _snap_err("bad_input", f"{act} needs ref=<id or URL>")
    if days is not None and (isinstance(days, bool)
                             or not isinstance(days, int)
                             or days < 0):
        return _snap_err("bad_input",
                         "days must be a non-negative int "
                         "(0 = keep forever)")
    if act == "retention" and days is None:
        return _snap_err("bad_input", "retention needs days=<n>")
    provenance = ("snapshot organ: own store, content/render "
                  "hashes, vantage and rendered-vs-raw named; "
                  "reference copies never sole evidence")
    base = {"ok": True, "action": act, "provenance": provenance}
    if act in ("home", "actions", "sources", "kinds"):
        rows = ([{"name": n, "note": d}
                 for n, d in _SNAPSHOT_CATALOGUE]
                if act in ("home", "actions")
                else list(_SNAPSHOT_SOURCES if act == "sources"
                          else _SNAPSHOT_KINDS))
        out = {**base, "catalogue": rows[offset:offset + limit],
               **_snap_page(rows, limit, offset),
               "actions": list(SNAPSHOT_QUERY_ACTIONS),
               "reads": ["status", "home", "actions", "sources",
                         "kinds", "list", "show", "verify"],
               "writes": ["capture", "seed", "prune", "retention"],
               "post_only": ["capture", "seed", "cite", "prune",
                             "retention"],
               "retention_note": "0 days = keep forever"}
        home_path = home or _home_of(context)
        if home_path:
            out["store"] = str(Path(home_path) / "data"
                               / "snapshots.json")
        return out
    own = store if store is not None else (
        SnapshotStore(home) if home else _store_of(context))
    try:
        if act in ("status", "list"):
            rows = [_snap_row(s) for s in own.list()
                    if (not kind or s.kind == kind)
                    and (not source or s.source == source)]
            out = {**base, "snapshots": rows[offset:offset + limit],
                   **_snap_page(rows, limit, offset),
                   "retention_days": own.retention_days,
                   "store": str(own.path)}
            if act == "status":
                total = 0
                for snap in own.list():
                    snap_dir = own.snapshot_dir(snap.id)
                    if snap_dir.is_dir():
                        total += sum(p.stat().st_size
                                     for p in snap_dir.rglob("*")
                                     if p.is_file())
                out["bytes"] = total
                out["held"] = len(own.list())
            return out
        if act in ("show", "cite", "verify"):
            snap = _find(own, ref)
            if snap is not None and not ref.startswith(
                    ("http://", "https://")) and own.get(ref) is None:
                matches = [s for s in own.list()
                           if s.id.startswith(ref)]
                if len(matches) > 1:
                    return _snap_err(
                        "bad_input",
                        f"prefix {ref!r} matches "
                        f"{len(matches)} snapshots — use more "
                        "characters or the full id/URL",
                        candidates=[s.id for s in matches])
            if snap is None:
                return _snap_err(
                    "not_found",
                    "no snapshot matches that id or URL")
            if act == "verify":
                # Resolve prefix/URL first: organ verify is
                # exact-id only, so a prefix used to false-fail.
                result = verify(own, snap.id)
                if not result.get("ok"):
                    return _snap_err(
                        "integrity",
                        str(result.get("error")
                            or "receipt does not verify"),
                        id=snap.id, url=snap.url)
                return {**base, **result}
            if act == "show":
                assets = list(snap.assets)
                return {**base, "snapshot": _snap_row(snap),
                        "receipt": format_snapshot_reply(snap),
                        "cite": cite_line(snap),
                        "assets": assets[offset:offset + limit],
                        **_snap_page(assets, limit, offset)}
            dom_path = Path(snap.dom_path)
            text = (snapshot_text(dom_path.read_text(
                        encoding="utf-8", errors="replace"))
                    if dom_path.is_file() else "")
            lines = text.splitlines()
            return {**base, "id": snap.id, "url": snap.url,
                    "cite": cite_line(snap),
                    "lines": lines[offset:offset + limit],
                    "text": "\n".join(lines[offset:offset + limit]),
                    **_snap_page(lines, limit, offset)}
        if act == "capture":
            snap = capture(url, store=own, renderer=renderer,
                           fetcher=fetcher)
            return {**base, "snapshot": _snap_row(snap),
                    "receipt": format_snapshot_reply(snap),
                    "cite": cite_line(snap)}
        if act == "seed":
            snap = seed(url, source=source, store=own,
                        fetcher=fetcher)
            return {**base, "snapshot": _snap_row(snap),
                    "receipt": format_snapshot_reply(snap),
                    "cite": cite_line(snap)}
        if act == "prune":
            window = own.retention_days if days is None else days
            if dry_run:
                import time as _time
                cutoff = _time.time() - window * 86400
                doomed = ([] if window <= 0 else
                          [s.id for s in own.list()
                           if s.captured_at < cutoff])
                return {**base, "dry_run": True,
                        "would_remove": doomed,
                        "removed_count": 0,
                        "kept": len(own.list()),
                        "retention_days": window}
            return {**base, "dry_run": False,
                    **prune(own, older_than_days=days)}
        if act == "retention":
            return {**base, **set_retention(own, days)}
    except ValueError as exc:
        # Organ ValueError on capture/seed = fetch/archive failure
        # (URL/source already validated above): upstream, named.
        return _snap_err("upstream", str(exc))
    except Exception as exc:  # noqa: BLE001 - honest, never faked
        return _snap_err("upstream", f"snapshot failed: {exc}")
    return _snap_err("bad_input", f"unknown snapshot action {act!r}")


def format_snapshot_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Snapshots: {out.get('error') or 'failed'}"
    act = out.get("action")
    if act in ("home", "actions", "sources", "kinds"):
        lines = ["Snapshots — page receipts with hashes"]
        lines += [f"• {r['name']}: {r['note']}"
                  for r in out.get("catalogue", [])]
        if out.get("has_more"):
            lines.append(f"… {out['total'] - out['offset'] - out['count']} more")
        return "\n".join(lines)
    if act in ("status", "list"):
        head = (f"Snapshots: {out.get('held', out.get('total', 0))} held"
                + (f", {out['bytes']} bytes" if "bytes" in out else "")
                + f", retention {out.get('retention_days')}d"
                  " (0 = forever)")
        lines = [head]
        lines += [f"• {r['id']} {r['url']} ({r['kind']}/"
                  f"{r['source']}, {r['captured_iso']})"
                  for r in out.get("snapshots", [])]
        if out.get("has_more"):
            lines.append("… more — ask for the next page")
        return "\n".join(lines)
    if act in ("capture", "seed", "show"):
        return str(out.get("receipt") or out.get("cite") or "saved")
    if act == "cite":
        return f"{out.get('cite')}\n{out.get('text', '')}".strip()
    if act == "verify":
        return (f"Verified {out.get('id')} — hashes match "
                f"({out.get('kind')}/{out.get('source')})")
    if act == "prune":
        if out.get("dry_run"):
            return (f"Prune preview: {len(out.get('would_remove', []))} "
                    "would go, nothing deleted")
        return (f"Pruned {out.get('removed_count', 0)} snapshot(s), "
                f"{out.get('kept', 0)} kept")
    if act == "retention":
        return f"Retention set: {out.get('retention_days')} day(s)"
    return "Snapshots: done"
