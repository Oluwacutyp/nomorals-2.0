"""Share tool: ``share_file`` — expiring file shares (File.io build-new).

Devon mints a share over a file she already holds and hands back
a link that dies on its own: after the download budget is spent
or the expiry passes, the link 404s and the bytes are gone from
storage. One tool, action-dispatched, over
:mod:`nomorals.storage.share`; the organ owns the record, the
budget, the expiry and the reaper; this module is only the
surface.

``action=mint`` shares a file (``file=<path or blob:<sha>>``,
``downloads=<budget, default 1>``, ``expire=<14d default | 90s |
30m | 6h | 2d | 1w | friday | 2026-12-25 | never>``) and returns
the link. ``action=list`` lists live shares as metadata with
links, never contents. ``action=revoke`` kills a share early
(``share_id=<id>``). ``action=status`` reports the live count,
the journal length and the sweep job.

Owner-minted only: the tool never accepts an upload, and the
recipient only downloads. Anyone holding the link can download
until the budget dies or the expiry passes — that is the design,
and the mint reply says so. The link is host-network-only unless
the owner fronts the API with a tunnel; the reply says that too.
The tool never logs a share's token.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..storage.share import (
    SHARE_JOB,
    SHARE_SPEC,
    ShareStore,
    list_shares,
    mint_share,
    parse_share_expiry,
    revoke_share,
)

__all__ = ["register", "SHARE_QUERY_ACTIONS", "share_is_write",
           "share_query", "format_share_query"]


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def _base_url_of(context: Any) -> str:
    """The API server's public prefix for share links.

    No hostnames/ports are hardcoded: the configured API bind
    address wins, ``0.0.0.0`` falls back to loopback (host-network
    only — the mint reply says so), and an empty setting means the
    link is just the path. A tunnel in front of the API is the
    owner's call; the tool never invents a public host.
    """
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    api = getattr(settings, "api", None) if settings is not None else None
    host = str(getattr(api, "host", "") or "").strip()
    port = getattr(api, "port", None)
    if not host or not port:
        return ""
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    try:
        return f"http://{host}:{int(port)}"
    except (TypeError, ValueError):
        return ""


def register(registry: Any) -> None:
    """Attach the ``share_file`` tool."""
    context = registry.context

    @registry.register(
        "share_file",
        description=(
            "Share a file with a link that dies on its own: mint a "
            "share over a file Devon already holds and get back a "
            "link — after the download budget is spent or the expiry "
            "passes, the link 404s and the bytes are gone from "
            "storage. action=mint shares a file (file=<path or "
            "blob:<sha256>>, downloads=<budget, default 1>, "
            "expire=<14d default | 90s | 30m | 6h | 2d | 1w | a weekday "
            "like friday | an ISO date like 2026-12-25 | never>) and "
            "returns the link. action=list lists live shares as "
            "metadata with links, never contents. action=revoke kills "
            "a share early (share_id=<id>). action=status reports the "
            "live count, the journal length and the sweep job. "
            "Owner-minted only — the tool never accepts an upload, "
            "recipients only download. Anyone holding the link can "
            "download until the budget dies or the expiry passes, and "
            "the link is host-network-only unless the API is fronted "
            "with a tunnel."
        ),
        capability=Capability.FS_WRITE,
    )
    def share_file_tool(action: str = "mint", file: str = "",
                        downloads: int = 1, expire: str = "",
                        share_id: str = "") -> dict[str, Any]:
        if action is not None and not isinstance(action, str):
            raise ValueError("share_file action must be a string")
        for _label, _value in (("file", file), ("expire", expire),
                               ("share_id", share_id)):
            if _value is not None and not isinstance(_value, str):
                raise ValueError(f"share_file {_label} must be a string")
        verb = (action or "mint").strip().lower()
        home = _home_of(context)
        if home is None:
            raise ValueError("share_file needs a home (settings.home)")
        try:
            store = ShareStore(home)
        except Exception as exc:  # noqa: BLE001 - share never crashes the caller
            return {"ok": False, "action": verb,
                    "error": f"share store unavailable: {exc}"}
        base_url = _base_url_of(context)
        if verb == "mint":
            if not (file or "").strip():
                raise ValueError("share_file mint needs a file (path or blob:<sha256>)")
            try:
                parsed = parse_share_expiry(expire if expire else None)
            except ValueError as exc:
                raise ValueError(str(exc)) from exc
            try:
                if parsed is None:
                    out = mint_share(store, file.strip(), downloads=downloads,
                                     never=True)
                else:
                    out = mint_share(store, file.strip(), downloads=downloads,
                                     expires_in_s=max(0.0, parsed - time.time()))
            except Exception as exc:  # noqa: BLE001 - a failed mint is a refusal, not a crash
                return {"ok": False, "action": "mint",
                        "error": f"could not mint share: {exc}"}
            if not out.get("ok"):
                return out
            if base_url and out.get("link"):
                out["link"] = base_url.rstrip("/") + str(out["link"])
            out["note"] = ("anyone holding this link can download until "
                           "the budget dies or the expiry passes; the link "
                           "is host-network-only unless the API is fronted "
                           "with a tunnel")
            return out
        if verb == "list":
            return {"ok": True, "action": "list",
                    "shares": list_shares(store, base_url=base_url)}
        if verb == "revoke":
            if not (share_id or "").strip():
                raise ValueError("share_file revoke needs a share_id")
            revoked = revoke_share(store, share_id.strip())
            return {"ok": revoked, "action": "revoke",
                    "share_id": share_id.strip(),
                    "error": "" if revoked else "no such live share"}
        if verb == "status":
            return {"ok": True, "action": "status",
                    "live": len(list_shares(store)),
                    "journal": len(store.journal_entries()),
                    "job": SHARE_JOB, "spec": SHARE_SPEC}
        raise ValueError(f"unknown share_file action {verb!r} "
                         "(mint | list | revoke | status)")


# ── share_query: parity composition (Wave 181) ───────────────────
# Composes the share organ (mint/list/revoke/status over
# nomorals.storage.share) into one validated query surface for
# endpoint / brain / plain-words parity. No second store, no
# second expiry parser, no second budget: mint/revoke delegate to
# the exact organ the share_file tool and /share chat command
# drive. Reads are paged; mint/revoke are POST-only. List/show
# return the organ's metadata exactly — link included, as the
# brain tool and chat list already hand it to the owner; the
# token itself is never logged and no action accepts one, so it
# never rides a query string.

SHARE_QUERY_ACTIONS = (
    "status", "home", "actions", "expiries", "list", "show",
    "mint", "revoke")
_SHARE_ALIASES = {"catalogue": "actions", "catalog": "actions",
                  "shares": "list", "describe": "show",
                  "create": "mint", "delete": "revoke"}
_SHARE_WRITE_ACTIONS = frozenset(("mint", "revoke"))
_SHARE_SOURCE = ("Devon share organ (owner-minted expiring links "
                 "over the house blob store; anyone holding a link "
                 "can download until the budget or expiry dies, "
                 "host-network-only unless the API is fronted "
                 "with a tunnel)")
_SHARE_EXPIRIES = (
    {"spec": "90s", "seconds": 90.0, "note": "ninety seconds"},
    {"spec": "30m", "seconds": 1800.0, "note": "thirty minutes"},
    {"spec": "6h", "seconds": 21600.0, "note": "six hours"},
    {"spec": "2d", "seconds": 172800.0, "note": "two days"},
    {"spec": "1w", "seconds": 604800.0, "note": "one week"},
    {"spec": "14d", "seconds": 1209600.0,
     "note": "default when expire is omitted"},
    {"spec": "friday", "seconds": None,
     "note": "end of the next such weekday (any weekday name)"},
    {"spec": "YYYY-MM-DD", "seconds": None,
     "note": "end of that ISO date; must still be in the future"},
    {"spec": "never", "seconds": None,
     "note": "no expiry; the download budget still applies"},
)
_BLOB_REF_RE = re.compile(r"^blob:[0-9a-f]{64}$")


def share_is_write(action: str) -> bool:
    """True when the action mints or kills a share (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _SHARE_ALIASES.get(act, act) in _SHARE_WRITE_ACTIONS


def _sq_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _SHARE_SOURCE}


def _sq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _sq_resolve_file(file: str, context: Any):
    """(source_for_mint, error) — a blob ref passes through; a path
    is confined to the workspace when the context carries one
    (endpoint surface, compress/filesystem precedent), otherwise
    taken as given (brain/chat parity). Existence is checked here
    so a missing file is named before the store is touched."""
    if file.startswith("blob:"):
        if not _BLOB_REF_RE.match(file):
            return None, _sq_err(
                "bad blob ref — blob:<64 lowercase hex>",
                action="mint")
        return file, None
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    workspace = getattr(settings, "workspace_dir", None) \
        if settings is not None else None
    candidate = Path(file).expanduser()
    if workspace:
        root = Path(str(workspace)).expanduser().resolve()
        resolved = (candidate if candidate.is_absolute()
                    else root / candidate).resolve()
        if resolved != root and root not in resolved.parents:
            return None, _sq_err(
                "file escapes the workspace — give a workspace "
                "file or a blob:<sha256> ref", kind="refused",
                action="mint")
        candidate = resolved
    if not candidate.is_file():
        return None, _sq_err(f"no such file: {file}",
                             kind="not_found", action="mint")
    return str(candidate), None


def share_query(action: str = "status", *, file: str = "",
                downloads: Any = 1, expire: str = "",
                share_id: str = "", filename: str = "",
                limit: Any = 20, offset: Any = 0,
                home: Any = None, store: Any = None,
                context: Any = None) -> dict[str, Any]:
    """Compose the share organ exactly. All validation (unknown
    action, bool paging/downloads, bad or past expiry, missing
    file/share_id, workspace escape) runs before the store is
    touched; a missing file/blob/share is not_found, no home is
    unavailable, a dead store is unavailable — never a faked link.
    """
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _SHARE_ALIASES.get(raw, raw)
    if action not in SHARE_QUERY_ACTIONS:
        return _sq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(SHARE_QUERY_ACTIONS)}",
                       action=action)
    for label, value in (("limit", limit), ("offset", offset),
                         ("downloads", downloads)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _sq_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _sq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if downloads < 1:
        return _sq_err("downloads must be a whole number >= 1",
                       action=action)
    for label, value in (("file", file), ("expire", expire),
                         ("share_id", share_id),
                         ("filename", filename)):
        if value is not None and not isinstance(value, str):
            return _sq_err(f"{label} must be a string",
                           action=action)
    if home is not None and not isinstance(home, (str, Path)):
        return _sq_err("home must be a string", action=action)
    file = (file or "").strip()
    expire = (expire or "").strip()
    share_id = (share_id or "").strip()
    filename = (filename or "").strip()
    parsed_expiry: float | None = None
    expiry_given = bool(expire)
    if action == "mint" or expiry_given:
        try:
            parsed_expiry = parse_share_expiry(expire or None)
        except ValueError as exc:
            return _sq_err(str(exc), action=action)
    source = None
    if action == "mint":
        if not file:
            return _sq_err("share mint needs file=<path or "
                           "blob:<sha256>>", action=action)
        source, err = _sq_resolve_file(file, context)
        if err is not None:
            return err
    if action in ("show", "revoke") and not share_id:
        return _sq_err(f"share {action} needs share_id=<id>",
                       action=action)

    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(SHARE_QUERY_ACTIONS),
        "post_only": [a for a in SHARE_QUERY_ACTIONS
                      if share_is_write(a)],
        "job": SHARE_JOB, "spec": SHARE_SPEC,
        "source": _SHARE_SOURCE}
    if action == "expiries":
        rows = [dict(r) for r in _SHARE_EXPIRIES]
        page, meta = _sq_page(rows, limit, offset)
        return {**base, "expiries": page, **meta,
                "note": "any <number><s|m|h|d|w> works, e.g. 45m, "
                        "1.5h, 2w; zero and past expiries are refused"}

    resolved_home = str(home) if home else _home_of(context)
    own_store = store is None
    if own_store:
        if not resolved_home:
            if action in ("status", "home", "actions"):
                rows = [{"name": a, "write": share_is_write(a)}
                        for a in SHARE_QUERY_ACTIONS]
                page, meta = _sq_page(rows, limit, offset)
                return {**base, "catalogue": page, **meta,
                        "live": None, "journal": None,
                        "expiries": [r["spec"]
                                     for r in _SHARE_EXPIRIES],
                        "note": "no home resolved yet — mint a "
                                "share and Devon hands back a link "
                                "that dies on budget or expiry"}
            return _sq_err("share needs a home (settings.home)",
                           kind="unavailable", action=action)
        try:
            store = ShareStore(resolved_home)
        except Exception as exc:  # noqa: BLE001 - named, never faked
            return _sq_err(f"share store unavailable: {exc}",
                           kind="unavailable", action=action)
    base_url = _base_url_of(context)
    try:
        if action in ("status", "home", "actions"):
            rows = [{"name": a, "write": share_is_write(a)}
                    for a in SHARE_QUERY_ACTIONS]
            page, meta = _sq_page(rows, limit, offset)
            return {**base, "catalogue": page, **meta,
                    "live": len(list_shares(store)),
                    "journal": len(store.journal_entries()),
                    "expiries": [r["spec"] for r in _SHARE_EXPIRIES],
                    "note": "mint returns a link anyone holding it "
                            "can download from until the budget or "
                            "expiry dies"}
        if action == "list":
            rows = list_shares(store, base_url=base_url)
            page, meta = _sq_page(rows, limit, offset)
            return {**base, "shares": page, **meta}
        if action == "show":
            for row in list_shares(store, base_url=base_url):
                if row["share_id"] == share_id:
                    return {**base, "share": row}
            return _sq_err(f"no live share {share_id}",
                           kind="not_found", action=action)
        if action == "revoke":
            if not revoke_share(store, share_id):
                return _sq_err(f"no live share {share_id}",
                               kind="not_found", action=action)
            return {**base, "share_id": share_id, "revoked": True}
        # mint: expiry was parsed in validation; re-derive the
        # remaining duration so a deadline that passed meanwhile
        # is refused, not clamped into a stillborn share.
        assert source is not None
        if not expiry_given:
            # expire omitted: the organ's own 14-day default.
            out = mint_share(store, source, downloads=downloads,
                             filename=filename)
        elif parsed_expiry is None:
            out = mint_share(store, source, downloads=downloads,
                             never=True, filename=filename)
        else:
            remaining = parsed_expiry - time.time()
            if remaining <= 0:
                return _sq_err(
                    "bad share expiry — that moment is already "
                    "past; the expiry must be in the future, or "
                    "'never'", action=action)
            out = mint_share(store, source, downloads=downloads,
                             expires_in_s=remaining,
                             filename=filename)
        if not out.get("ok"):
            message = str(out.get("error") or "could not mint share")
            if message.startswith(("no blob", "no such file")):
                kind = "not_found"
            elif message.startswith(("could not store",
                                     "could not record")):
                kind = "unavailable"
            else:
                kind = "bad_input"
            return _sq_err(message, kind=kind, action=action)
        if base_url and out.get("link"):
            out["link"] = base_url.rstrip("/") + str(out["link"])
        out["note"] = ("anyone holding this link can download "
                       "until the budget dies or the expiry "
                       "passes; the link is host-network-only "
                       "unless the API is fronted with a tunnel")
        return {**base, **out}
    except Exception as exc:  # noqa: BLE001 - dead store named, not faked
        return _sq_err(f"share store unavailable: {exc}",
                       kind="unavailable", action=action)
    finally:
        if own_store and store is not None:
            store.close()


def _sq_when(expires_at: Any) -> str:
    if expires_at is None:
        return "never"
    try:
        return time.strftime("%Y-%m-%d %H:%M",
                             time.localtime(float(expires_at)))
    except (OverflowError, OSError, ValueError, TypeError):
        return f"epoch {expires_at}"


def format_share_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity. Links are shown to
    the owner exactly as list/mint hand them over; nothing here
    is logged."""
    if not out.get("ok"):
        return f"Share: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in ("status", "home", "actions"):
        live = out.get("live")
        lines.append("Share actions"
                     + (f" ({live} live share(s)):"
                        if live is not None else ":"))
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "expiries":
        lines.append("Share expiries:")
        lines += [f"• {r['spec']} — {r['note']}"
                  for r in out.get("expiries") or []]
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "list":
        rows = out.get("shares") or []
        if not rows:
            lines.append("No live shares.")
        else:
            lines.append(f"Live shares ({out.get('total')}):")
            for r in rows:
                lines.append(
                    f"• {r['share_id']} · {r['filename']} · "
                    f"{r['downloads_left']} left · expires "
                    f"{_sq_when(r.get('expires_at'))}")
                lines.append(f"  {r['link']}")
    elif action == "show":
        r = out.get("share") or {}
        lines.append(
            f"{r.get('share_id')} · {r.get('filename')} "
            f"({r.get('size')} bytes) · {r.get('downloads_left')} "
            f"left · expires {_sq_when(r.get('expires_at'))}")
        lines.append(str(r.get("link") or ""))
    elif action == "mint":
        lines.append(f"Shared — {out.get('filename')} "
                     f"({out.get('size')} bytes)")
        lines.append(str(out.get("link") or ""))
        lines.append(f"{out.get('downloads_left')} download(s) "
                     f"left · expires "
                     f"{_sq_when(out.get('expires_at'))}")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "revoke":
        lines.append(f"Revoked {out.get('share_id')} — the link "
                     "is dead now.")
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)
