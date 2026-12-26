"""The ``publicface`` tool: Devon drives the publishing gate herself.

The publicface organ (``nomorals.publicface``) had a chat surface
(``/publicface list|draft|approve|unpublish|remove|show``) and the
API server's ``/p/<slug>`` route, but no brain tool and no CLI —
``list_public`` / ``unpublish`` had no production caller at all
outside tests and the shows path. This tool is the missing surface,
action-dispatched over the same :class:`PublicPageStore` chat uses
(``<home>/data/publicface.json``).

The gate's rules do not move: a page publishes ONLY when the call
passes ``approve=true`` (the owner's explicit approval in that
call) AND the private-data scan finds no markers. Drafting never
publishes; approving a leaking page leaves it a draft and says
which markers fired. That approval gate is owner sovereignty —
Devon never publishes the owner's pages without the owner saying
so in the call — not a content policy.

Wave 220 parity composition: ``publicface_query`` composes the
same organ exactly — no second store, gate or scanner — behind
status/home/actions/packs/pages/page/public reads (paged,
creating nothing) and draft/approve/publish/unpublish/remove/
scan writes (POST-only, so page content never rides a query
string). The brain tool, ``nm publicface`` CLI and
``/publicface`` chat verb delegate to the same query, legacy
plain-words shapes kept. Validation runs before the store or
the network is touched; ``"false"``/0/1 is not an approval, an
empty id never resolves to the only page, a corrupt store is
named and quarantined by name on save rather than silently
emptied, and no filesystem path or server endpoint is echoed.
"""

from __future__ import annotations

import copy
import os
import re
from pathlib import Path
from typing import Any

__all__ = ["PUBLICFACE_QUERY_ACTIONS", "api_server_state",
           "format_publicface_query", "publicface_is_write",
           "publicface_query", "publicface_store", "register",
           "run_publicface"]

PUBLICFACE_QUERY_ACTIONS = (
    "status", "home", "actions", "packs", "pages", "page",
    "public", "draft", "approve", "publish", "unpublish",
    "remove", "scan")
_PF_ALIASES = {"list": "pages", "show": "page",
               "catalogue": "actions", "catalog": "actions",
               "links": "public", "create": "draft",
               "delete": "remove"}
_PF_WRITE_ACTIONS = frozenset((
    "draft", "approve", "publish", "unpublish", "remove", "scan"))
_PF_SOURCE = (
    "Devon publicface organ (nomorals.publicface — the "
    "owner-approved publishing gate over the durable page "
    "store; provenance the owner's own pages, published only "
    "with the owner's explicit approval in the call and no "
    "private-data markers, served at /p/<slug> while the API "
    "server runs)")
_PF_RELEVANCE = {
    "query": ("actions", "packs", "pages", "public"),
    "target": ("page", "approve", "publish", "unpublish", "remove"),
    "pack": ("packs", "pages", "public", "draft"),
    "title": ("draft", "scan"),
    "text": ("draft", "scan"),
    "slug": ("draft",),
    "page_status": ("pages",),
    "approve": ("approve", "publish"),
}
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def publicface_is_write(action: Any) -> bool:
    """True when the action writes or carries page content
    (POST-only): draft/approve/publish/unpublish/remove/scan."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _PF_ALIASES.get(act, act) in _PF_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None)
    if home is None:
        home = getattr(settings, "home", None)
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then ~/.nomorals. A blank home is no home at all,
    never a relative ``data/`` folder in the cwd and never a
    silent in-memory store whose drafts vanish (wave 220)."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    env = (os.environ.get("NM_HOME") or "").strip()
    if env:
        return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def publicface_store(context: Any, home: Any = None) -> Any:
    """The PublicPageStore, durable under the resolved home."""
    from ..publicface.publish import PublicPageStore

    resolved = _resolve_home(context, home)
    return PublicPageStore(
        str(Path(resolved) / "data" / "publicface.json"))


def _api_candidates(context: Any) -> list[tuple[str, int]]:
    """Where the API server (the /p/ route) might be listening.

    The configured ``api.host``/``api.port`` first, then the ``nm
    serve`` default port 8787 on loopback — the two places a page
    can actually resolve from. Garbage host/port settings are
    dropped, never laundered through str()/int() into a probe of
    somewhere unintended. No network is touched beyond a
    loopback-configured GET with a short timeout, and the
    candidates themselves are never echoed in a reply.
    """
    seen: list[tuple[str, int]] = []
    settings = getattr(context, "settings", None) if context else None
    api = getattr(settings, "api", None) if settings else None
    host = getattr(api, "host", None) if api else None
    port = getattr(api, "port", None) if api else None
    if (isinstance(host, str) and host.strip()
            and not any(c in host for c in " /\\@")
            and isinstance(port, int) and not isinstance(port, bool)
            and 1 <= port <= 65535):
        seen.append((host.strip(), port))
    if ("127.0.0.1", 8787) not in seen:
        seen.append(("127.0.0.1", 8787))
    return seen


def _probe_public_page(context: Any, slug: str,
                       timeout_s: float = 1.0) -> tuple[bool, str]:
    """Is /p/<slug> actually served right now?

    Returns (reachable, label) — the label names no host or
    port, so a reply never echoes the server endpoint.
    """
    import http.client
    from urllib.parse import quote

    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        return False, ""
    if (isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not 0 < float(timeout_s) <= 5):
        raise ValueError("timeout_s must be between 0 and 5")
    for host, port in _api_candidates(context):
        try:
            conn = http.client.HTTPConnection(
                host, port, timeout=float(timeout_s))
            conn.request("GET", f"/p/{quote(slug, safe='')}")
            resp = conn.getresponse()
            resp.read()
            conn.close()
            if resp.status == 200:
                return True, "api server"
        except Exception:  # noqa: BLE001 — unreachable is a report
            continue
    return False, ""


def api_server_state(context: Any,
                     slugs: list[str] | None = None) -> dict[str, Any]:
    """Honest serving state for the /p/ route.

    ``reachable`` is True only when a GET to a public page
    returned 200 (or, with no public pages, something is
    listening) — a page marked public while the server is down
    is published to the store, not live on the wire, and this
    says so. No host, port or candidate endpoint is echoed.
    """
    if slugs is not None and (
            isinstance(slugs, (str, bytes))
            or not isinstance(slugs, (list, tuple))
            or any(not isinstance(s, str) for s in slugs)):
        # A bare slug string must never char-split into probes.
        raise TypeError("slugs must be a list of slug strings")
    reachable = False
    if slugs:
        for slug in slugs:
            reachable, _where = _probe_public_page(context, slug)
            if reachable:
                break
    else:
        import socket

        for host, port in _api_candidates(context):
            try:
                with socket.create_connection((host, port), timeout=0.5):
                    reachable = True
                    break
            except OSError:
                continue
    return {
        "reachable": reachable,
        "candidate_count": len(_api_candidates(context)),
        "start_hint": "nm serve",
    }


def _pf_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _PF_SOURCE, **extra}
    out["reply"] = format_publicface_query(out)
    return out


def _pf_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _page_row(page: Any, *, content: bool = False) -> dict[str, Any]:
    row = {
        "id": page.id, "title": page.title, "pack": page.pack,
        "slug": page.slug, "status": page.status,
        "owner_approved": page.owner_approved,
        "created": page.created.isoformat(),
        "url_path": (f"/p/{page.slug}"
                     if page.status == "public" else None),
        "content_chars": len(page.content),
    }
    if content:
        row["content"] = page.content
    return row


def _resolve_page(store: Any, ref: str):
    """(page, error_kind): exact id, else unique id-prefix.

    An empty ref resolves nothing (it used to match the only
    page by prefix), and an ambiguous prefix is bad_input,
    never a silent first match or a misleading not_found.
    """
    ref = ref.strip()
    if not ref:
        return None, "bad_input"
    if ref in store.pages:
        return store.pages[ref], ""
    matches = [p for pid, p in store.pages.items()
               if pid.startswith(ref)]
    if len(matches) == 1:
        return matches[0], ""
    if len(matches) > 1:
        return None, "bad_input"
    if getattr(store, "corrupt", False) or getattr(
            store, "bad_rows", 0):
        # The page may be in the damaged rows — say so honestly
        # instead of claiming it does not exist.
        return None, "refused"
    return None, "not_found"


def publicface_query(action: str = "status", *, query: str = "",
                     target: str = "", pack: str = "",
                     title: str = "", text: str = "",
                     slug: str = "", page_status: str = "",
                     approve: Any = None,
                     limit: Any = 20, offset: Any = 0,
                     home: Any = None,
                     context: Any = None) -> dict[str, Any]:
    """Compose the publicface organ exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip. Validation runs before the store or the network is
    touched; reads create nothing; draft/approve/publish/
    unpublish/remove/scan are the writes (POST-only)."""
    if action is not None and not isinstance(action, str):
        return _pf_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PF_ALIASES.get(raw, raw)
    if action not in PUBLICFACE_QUERY_ACTIONS:
        return _pf_err(
            "unknown publicface action — "
            + " | ".join(PUBLICFACE_QUERY_ACTIONS), action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _pf_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        # limit 0 refuses; it never widens to "all pages".
        return _pf_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _pf_err("home must be a non-blank path",
                       action=action)
    fields: dict[str, Any] = {
        "query": query, "target": target, "pack": pack,
        "title": title, "text": text, "slug": slug,
        "page_status": page_status, "approve": approve}
    for fname in ("query", "target", "pack", "title", "text",
                  "slug", "page_status"):
        value = fields[fname]
        if value is not None and not isinstance(value, str):
            return _pf_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = value or ""
    if approve is not None and not isinstance(approve, bool):
        return _pf_err(
            "approve must be a boolean — \"false\"/0/1 is not "
            "the owner's approval", action=action)
    # Silent-ignore fix: a field that does not belong to the
    # action refuses instead of being quietly dropped. An
    # approve=false outside approve/publish is the legacy
    # default and stays harmless; approve=true there refuses.
    for fname, actions in _PF_RELEVANCE.items():
        value = fields[fname]
        present = (value is not None and value != ""
                   and value is not False)
        if present and action not in actions:
            return _pf_err(
                f"{fname} does not belong to publicface {action}",
                action=action)
    target_ref = fields["target"].strip()
    pack_name = fields["pack"].strip()
    slug_name = fields["slug"].strip()
    status_filter = fields["page_status"].strip().lower()
    if action in ("page", "approve", "publish", "unpublish",
                  "remove") and not target_ref:
        return _pf_err(
            f"publicface {action} needs a page id", action=action)
    if action == "draft" and (
            not pack_name or not fields["title"].strip()
            or not fields["text"].strip()):
        return _pf_err(
            "publicface draft needs a pack, a title and content "
            "— draft <pack>, title <title>, text <content>.",
            action=action)
    if slug_name and not _SLUG_RE.match(slug_name):
        return _pf_err(
            "slug must be one lowercase URL segment",
            action=action)
    if status_filter and status_filter not in ("draft", "public"):
        return _pf_err(
            "page_status must be draft or public", action=action)
    if action == "scan" and not (
            fields["text"].strip() or fields["title"].strip()):
        return _pf_err(
            "scan needs text to check for private-data markers.",
            action=action)
    if action in ("approve", "publish") and approve is not True:
        # The owner's explicit approval, in this call, or the
        # page stays a draft — refused before the store is read.
        return _pf_err(
            "not published: approve needs the owner's explicit "
            "approval, so pass approve=true to publish it.",
            kind="refused", action=action)
    resolved_home = _resolve_home(context, home)
    needle = fields["query"].strip().lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _PF_SOURCE, **extra}
        out["reply"] = format_publicface_query(out)
        return out

    try:
        if action == "home":
            store_file = (Path(resolved_home) / "data"
                          / "publicface.json")
            return base(
                home=resolved_home,
                home_exists=Path(resolved_home).is_dir(),
                store_name="data/publicface.json",
                store_exists=store_file.is_file())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _PF_WRITE_ACTIONS}
                    for act in PUBLICFACE_QUERY_ACTIONS
                    if needle in act]
            page, paging = _pf_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _PF_WRITE_ACTIONS), **paging)
        if action == "scan":
            from ..publicface.publish import scan_private_data

            violations = scan_private_data(
                fields["title"], fields["text"])
            return base(violations=violations,
                        clean=not violations)
        store = publicface_store(context, resolved_home)
        damage = {"store_corrupt": bool(store.corrupt),
                  "bad_rows": int(store.bad_rows)}
        if action == "status":
            by_status: dict[str, int] = {}
            for page in store.pages.values():
                by_status[page.status] = (
                    by_status.get(page.status, 0) + 1)
            public_pages = [p for p in store.pages.values()
                            if p.status == "public"
                            and p.owner_approved]
            state = api_server_state(
                context, [p.slug for p in public_pages])
            return base(
                total=len(store.pages), by_status=by_status,
                public_total=len(public_pages),
                public_links=[f"/p/{p.slug}" for p in public_pages],
                api_reachable=state["reachable"],
                start_hint=state["start_hint"], **damage)
        if action == "packs":
            from ..publicface.publish import KNOWN_PACKS

            counts: dict[str, int] = {}
            for page in store.pages.values():
                counts[page.pack] = counts.get(page.pack, 0) + 1
            names = list(KNOWN_PACKS) + sorted(
                n for n in counts if n not in KNOWN_PACKS)
            rows = [{"pack": name, "known": name in KNOWN_PACKS,
                     "pages": counts.get(name, 0)}
                    for name in names
                    if needle in name.lower()
                    and (not pack_name or name == pack_name)]
            page, paging = _pf_page(rows, limit, offset)
            return base(packs=page, **paging, **damage)
        if action in ("pages", "public"):
            rows = []
            for page in store.pages.values():
                if action == "public" and not (
                        page.status == "public"
                        and page.owner_approved):
                    continue
                if status_filter and page.status != status_filter:
                    continue
                if pack_name and page.pack != pack_name:
                    continue
                if needle and needle not in " ".join((
                        page.id, page.title, page.pack,
                        page.slug, page.status)).lower():
                    continue
                rows.append(_page_row(page))
            page_rows, paging = _pf_page(rows, limit, offset)
            key = "pages" if action == "pages" else "public"
            return base(**{key: page_rows}, **paging, **damage)
        if action == "draft":
            from ..publicface.publish import PublicPage

            page = PublicPage(
                title=fields["title"], content=fields["text"],
                pack=pack_name, slug=slug_name)
            store.add(page)
            return base(page=_page_row(page), created=True,
                        quarantined=store.quarantined_name)
        # Everything left resolves one page by id/prefix.
        page, error_kind = _resolve_page(store, target_ref)
        if page is None:
            if error_kind == "bad_input":
                return _pf_err(
                    "ambiguous page id prefix — publicface list "
                    "shows ids.", action=action)
            if error_kind == "refused":
                return _pf_err(
                    "the publicface store is damaged, so that "
                    "page cannot be resolved honestly",
                    kind="refused", action=action)
            return _pf_err(
                "no page matching that id — publicface list "
                "shows ids.", kind="not_found", action=action)
        if action == "page":
            return base(page=_page_row(page, content=True),
                        **damage)
        if action in ("approve", "publish"):
            from ..publicface.publish import publish

            clash = [p for p in store.pages.values()
                     if p.id != page.id and p.slug == page.slug
                     and p.status == "public"
                     and p.owner_approved]
            if clash:
                # Publishing would mint a link that serves the
                # other page — refuse instead of lying.
                return _pf_err(
                    "another public page already uses that slug "
                    "— unpublish it first.",
                    kind="refused", action=action)
            candidate = copy.deepcopy(page)
            result = publish(candidate, owner_approved=True)
            store.put(candidate)
            if not result.published:
                return _pf_err(
                    f"left as draft: {candidate.title} — "
                    f"{result.reason}",
                    kind="refused", action=action,
                    violations=list(result.violations),
                    page=_page_row(candidate),
                    quarantined=store.quarantined_name)
            reachable, _where = _probe_public_page(
                context, candidate.slug)
            return base(page=_page_row(candidate), published=True,
                        url_path=f"/p/{candidate.slug}",
                        api_reachable=reachable,
                        quarantined=store.quarantined_name)
        if action == "unpublish":
            from ..publicface.publish import unpublish

            candidate = copy.deepcopy(page)
            unpublish(candidate)
            store.put(candidate)
            return base(page=_page_row(candidate),
                        quarantined=store.quarantined_name)
        if action == "remove":
            if page.status == "public":
                return _pf_err(
                    f"cannot remove {page.title} while it is "
                    f"public — publicface unpublish {page.id} "
                    "first.", kind="refused", action=action)
            store.remove(page.id)
            return base(page=_page_row(page), removed=True,
                        quarantined=store.quarantined_name)
    except ValueError as exc:
        # Organ refusals (symlinked store, duplicate id, bad
        # slug...) are refused, with the organ's path-free,
        # content-free message.
        return _pf_err(str(exc)[:400] or "publicface refused",
                       kind="refused", action=action)
    except OSError:
        return _pf_err(
            "the publicface store could not be written",
            kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _pf_err("publicface failed", kind="upstream",
                       action=action)
    return _pf_err("unknown publicface action", action=action)


def format_publicface_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces (legacy
    shapes kept)."""
    if not isinstance(out, dict):
        return "publicface: no result"
    if not out.get("ok"):
        return str(out.get("error") or "publicface failed")
    action = out.get("action", "")
    if action == "status":
        by_status = out.get("by_status") or {}
        total = out.get("total", 0)
        lines = [f"pages: {total} "
                 + (f"({', '.join(f'{k}: {v}' for k, v in sorted(by_status.items()))})"
                    if by_status else "(none yet)")]
        if out.get("public_links"):
            lines.append(
                "public: " + ", ".join(out["public_links"]))
        if out.get("store_corrupt") or out.get("bad_rows"):
            lines.append(
                "store: damaged rows are quarantined by name "
                "on the next save, never silently emptied.")
        if out.get("api_reachable"):
            lines.append(
                "API server: reachable — /p/ links resolve.")
        else:
            lines.append(
                "API server: NOT reachable — public pages are "
                "stored, not live; start it with `nm serve`.")
        return "\n".join(lines)
    if action == "home":
        return f"publicface home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return (f"publicface actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "packs":
        rows = out.get("packs", [])
        if not rows:
            return "no packs match."
        return "\n".join(
            [f"packs ({out.get('total', 0)}):"]
            + [f"  {r['pack']}: {r['pages']} page(s)"
               + (" (known)" if r.get("known") else "")
               for r in rows])
    if action == "pages":
        rows = out.get("pages", [])
        if not out.get("total"):
            return ("no pages yet — /publicface draft <pack> | "
                    "<title> | <content> records one.")
        lines = [f"pages ({out.get('total', 0)}):"]
        for row in rows:
            line = (f"  {row['id']}: {row['title']} "
                    f"({row['pack']}) — {row['status']}")
            if row["status"] == "public":
                line += f" — /p/{row['slug']}"
            lines.append(line)
        if out.get("has_more"):
            lines.append(
                f"  … ({out.get('count', 0)} of "
                f"{out.get('total', 0)}; more pages follow)")
        return "\n".join(lines)
    if action == "public":
        rows = out.get("public", [])
        if not out.get("total"):
            return "nothing is public right now."
        lines = ["public pages:"]
        for row in rows:
            lines.append(
                f"  {row['title']} ({row['pack']}) — "
                f"/p/{row['slug']}")
        if out.get("has_more"):
            lines.append(
                f"  … ({out.get('count', 0)} of "
                f"{out.get('total', 0)}; more pages follow)")
        return "\n".join(lines)
    if action == "page":
        row = out.get("page") or {}
        body = str(row.get("content") or "")
        if len(body) > 1000:
            body = (body[:1000]
                    + f"\n… ({row.get('content_chars', 0)} "
                      "chars total)")
        lines = [
            f"{row.get('title')} ({row.get('pack')}) — "
            f"{row.get('id')}",
            f"  status: {row.get('status')} · slug: "
            f"{row.get('slug')} · created: {row.get('created')}",
        ]
        if row.get("status") == "public":
            lines.append(f"  link: /p/{row.get('slug')}")
        lines.append("  " + body.replace("\n", "\n  "))
        return "\n".join(lines)
    if action == "draft":
        row = out.get("page") or {}
        return (f"draft recorded: {row.get('id')}: "
                f"{row.get('title')} ({row.get('pack')}) — "
                f"approve it with /publicface approve "
                f"{row.get('id')}.")
    if action in ("approve", "publish"):
        row = out.get("page") or {}
        if out.get("api_reachable"):
            return (f"published: {row.get('title')} — live at "
                    f"/p/{row.get('slug')} (verified reachable).")
        return (f"published: {row.get('title')} — stored as "
                f"public at /p/{row.get('slug')}, but the API "
                "server is NOT reachable right now — start it "
                "with `nm serve` for the link to resolve.")
    if action == "unpublish":
        return f"back to draft: {(out.get('page') or {}).get('title')}"
    if action == "remove":
        return f"removed draft: {(out.get('page') or {}).get('title')}"
    if action == "scan":
        violations = out.get("violations") or []
        if not violations:
            return "no private-data markers found."
        return ("private-data markers found: "
                + ", ".join(violations)
                + " — this must not go public.")
    return "publicface: done"


def run_publicface(context: Any, action: str = "list",
                   target: str = "", title: str = "",
                   text: str = "", approve: Any = False,
                   limit: Any = 100000, offset: Any = 0) -> str:
    """Run one publicface action. The CLI and chat surfaces call
    this too; it delegates to :func:`publicface_query` and
    returns the plain-words reply (legacy shape).

    Legacy field meanings: ``target`` is the pack for draft, the
    text for scan, and the page id/prefix otherwise.
    """
    raw = (action.strip().lower().replace("-", "_")
           if isinstance(action, str) else action)
    canonical = _PF_ALIASES.get(raw, raw) if isinstance(
        raw, str) else raw
    kwargs: dict[str, Any] = {
        "context": context, "limit": limit, "offset": offset,
        "title": title, "text": text}
    if canonical == "draft":
        kwargs["pack"] = target
    elif canonical == "scan":
        kwargs["text"] = text or target
    elif canonical in ("pages", "public", "packs", "actions"):
        kwargs["query"] = target
    else:
        kwargs["target"] = target
    if canonical in ("approve", "publish") or (
            approve is not False and approve is not None):
        kwargs["approve"] = approve
    out = publicface_query(action, **kwargs)
    return str(out.get("reply") or out.get("error")
               or "publicface failed")


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "publicface",
        description=(
            "Public face — the owner-approved publishing gate. Actions: "
            "status (counts + whether the API server actually serves "
            "/p/ right now); home, actions, packs; list/pages, public "
            "(only the live pages + their /p/ links), draft <pack> "
            "(title + text = the page), show/page <id>, approve <id> / "
            "publish <id> (same gate — needs approve=true, the owner's "
            "explicit approval; the gate still refuses content "
            "carrying private-data markers), unpublish <id>, remove "
            "<id> (drafts only), scan <text> (check for private-data "
            "markers before drafting). Lists page with limit/offset. "
            "Drafts are indistinguishable from missing on /p/; a page "
            "approved while the API server is down is stored public, "
            "not live — status says which."
        ),
        capability="publicface.manage",
        parameters={
            "action": "str — status|home|actions|packs|list|public|"
                      "draft|show|approve|publish|unpublish|"
                      "remove|scan",
            "target": "str — page id/prefix, pack (draft), text "
                      "(scan), or filter (list/public/packs)",
            "title": "str — page title (draft)",
            "text": "str — page content (draft)",
            "approve": "bool — approve only when true (default false)",
            "limit": "int — page size for lists (default 100)",
            "offset": "int — list offset (default 0)",
        },
    )
    def publicface(action: str = "list", target: str = "",
                   title: str = "", text: str = "",
                   approve: Any = False, limit: Any = 100,
                   offset: Any = 0) -> str:
        return run_publicface(context, action=action, target=target,
                              title=title, text=text,
                              approve=approve, limit=limit,
                              offset=offset)
    return None
