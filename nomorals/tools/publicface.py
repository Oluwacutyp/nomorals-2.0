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
which markers fired.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

__all__ = ["publicface_store", "register", "run_publicface",
           "api_server_state"]

_ACTIONS = ("list", "draft", "show", "approve", "publish", "unpublish",
            "remove", "scan", "public", "status")


def _api_candidates(context: Any) -> list[tuple[str, int]]:
    """Where the API server (the /p/ route) might be listening.

    The configured ``api.host``/``api.port`` first, then the ``nm
    serve`` default port 8787 on loopback — the two places a page
    can actually resolve from. No network is touched beyond a
    loopback GET with a short timeout.
    """
    seen: list[tuple[str, int]] = []
    settings = getattr(context, "settings", None) if context else None
    api = getattr(settings, "api", None) if settings else None
    host = str(getattr(api, "host", "") or "127.0.0.1")
    try:
        port = int(getattr(api, "port", 0) or 0)
    except (TypeError, ValueError):
        port = 0
    for cand in ((host, port), ("127.0.0.1", 8787)):
        if cand[1] and cand not in seen:
            seen.append(cand)
    return seen


def _probe_public_page(context: Any, slug: str,
                       timeout_s: float = 1.0) -> tuple[bool, str]:
    """Is /p/<slug> actually served right now? (host:port, reachable)."""
    import http.client

    for host, port in _api_candidates(context):
        try:
            conn = http.client.HTTPConnection(host, port,
                                             timeout=timeout_s)
            conn.request("GET", f"/p/{slug}")
            resp = conn.getresponse()
            resp.read()
            conn.close()
            if resp.status == 200:
                return True, f"{host}:{port}"
        except Exception:  # noqa: BLE001 — unreachable is a report
            continue
    return False, ""


def api_server_state(context: Any, slugs: list[str] | None = None) -> dict[str, Any]:
    """Honest serving state for the /p/ route.

    ``reachable`` is True only when a loopback GET to a public page
    returned 200 — a page marked public while the server is down is
    published to the store, not live on the wire, and this says so.
    """
    reachable, where = (False, "")
    if slugs:
        for slug in slugs:
            reachable, where = _probe_public_page(context, slug)
            if reachable:
                break
    else:
        # No public pages to probe: is anything listening at all?
        import socket

        for host, port in _api_candidates(context):
            try:
                with socket.create_connection((host, port), timeout=0.5):
                    reachable, where = True, f"{host}:{port}"
                    break
            except OSError:
                continue
    return {
        "reachable": reachable,
        "listening": where,
        "candidates": [f"{h}:{p}" for h, p in _api_candidates(context)],
        "start_hint": "nm serve",
    }


def publicface_store(context: Any) -> Any:
    """The PublicPageStore — durable under the home, in-memory without one."""
    from ..publicface.publish import PublicPageStore

    settings = getattr(context, "settings", None) if context else None
    home = getattr(settings, "home_path", None) if settings else None
    if home is None:
        return PublicPageStore()
    return PublicPageStore(str(Path(home) / "data" / "publicface.json"))


def _resolve(store: Any, ref: str) -> Any:
    ref = (ref or "").strip()
    if ref in store.pages:
        return store.pages[ref]
    matches = [p for pid, p in store.pages.items()
               if pid.startswith(ref)]
    return matches[0] if len(matches) == 1 else None


def run_publicface(context: Any, action: str = "list", target: str = "",
                   title: str = "", text: str = "",
                   approve: bool = False) -> str:
    """Run one publicface action. The CLI and chat surfaces call this too."""
    from ..publicface.publish import (
        PublicPage,
        list_public,
        publish,
        scan_private_data,
        unpublish,
    )

    action = (action or "list").lower().strip()
    store = publicface_store(context)

    if action == "list":
        if not store.pages:
            return ("no pages yet — publicface draft <pack> | <title> | "
                    "<content> records one.")
        lines = [f"pages ({len(store.pages)}):"]
        for page in store.pages.values():
            line = (f"  {page.id}: {page.title} ({page.pack}) — "
                    f"{page.status}")
            if page.status == "public":
                line += f" — /p/{page.slug}"
            lines.append(line)
        return "\n".join(lines)

    if action == "status":
        total = len(store.pages)
        by_status: dict[str, int] = {}
        public_links: list[str] = []
        for page in store.pages.values():
            by_status[page.status] = by_status.get(page.status, 0) + 1
            if page.status == "public":
                public_links.append(f"/p/{page.slug}")
        state = api_server_state(
            context, [p.slug for p in store.pages.values()
                      if p.status == "public"])
        lines = [f"pages: {total} "
                 + (f"({', '.join(f'{k}: {v}' for k, v in sorted(by_status.items()))})"
                    if by_status else "(none yet)")]
        if public_links:
            lines.append("public: " + ", ".join(public_links))
        if state["reachable"]:
            lines.append(f"API server: reachable at {state['listening']} "
                         "— /p/ links resolve.")
        else:
            lines.append("API server: NOT reachable on "
                         + ", ".join(state["candidates"])
                         + " — public pages are stored, not live; "
                         "start it with `nm serve`.")
        return "\n".join(lines)

    if action == "public":
        links = list_public(list(store.pages.values()))
        if not links:
            return "nothing is public right now."
        lines = ["public pages:"]
        for link in links:
            lines.append(f"  {link.title} ({link.pack}) — {link.url_path}")
        return "\n".join(lines)

    if action == "draft":
        # target = pack, title = title, text = content
        pack = (target or "").strip()
        if not pack or not (title or "").strip() or not (text or "").strip():
            return ("publicface draft needs a pack, a title and content — "
                    "draft <pack>, title <title>, text <content>.")
        try:
            page = store.add(PublicPage(title=title, content=text,
                                        pack=pack))
        except ValueError as exc:
            return str(exc)
        return (f"draft recorded: {page.id}: {page.title} ({page.pack}) — "
                f"approve it with publicface approve {page.id}.")

    if action == "show":
        page = _resolve(store, target)
        if page is None:
            return (f"no page matching {target.strip()!r} — "
                    "publicface list shows ids.")
        body = page.content
        if len(body) > 1000:
            body = body[:1000] + f"\n… ({len(page.content)} chars total)"
        lines = [
            f"{page.title} ({page.pack}) — {page.id}",
            f"  status: {page.status} · slug: {page.slug} · "
            f"created: {page.created.isoformat()}",
        ]
        if page.status == "public":
            lines.append(f"  link: /p/{page.slug}")
        lines.append("  " + body.replace("\n", "\n  "))
        return "\n".join(lines)

    if action in ("approve", "publish"):
        page = _resolve(store, target)
        if page is None:
            return (f"no page matching {target.strip()!r} — "
                    "publicface list shows ids.")
        if not approve:
            return (f"not published: {page.title} stays a draft — "
                    "approve needs the owner's explicit approval, "
                    "so pass approve=true to publish it.")
        result = publish(page, owner_approved=True)
        store.put(page)
        if not result.published:
            return f"left as draft: {page.title} — {result.reason}"
        reachable, where = _probe_public_page(context, page.slug)
        if reachable:
            return (f"published: {page.title} — live at /p/{page.slug} "
                    f"(verified reachable on {where}).")
        return (f"published: {page.title} — stored as public at "
                f"/p/{page.slug}, but the API server is NOT reachable "
                f"right now — start it with `nm serve` for the link "
                f"to resolve.")

    if action == "unpublish":
        page = _resolve(store, target)
        if page is None:
            return (f"no page matching {target.strip()!r} — "
                    "publicface list shows ids.")
        unpublish(page)
        store.put(page)
        return f"back to draft: {page.title}"

    if action == "remove":
        page = _resolve(store, target)
        if page is None:
            return (f"no page matching {target.strip()!r} — "
                    "publicface list shows ids.")
        if page.status == "public":
            return (f"cannot remove {page.title} while it is public — "
                    f"publicface unpublish {page.id} first.")
        store.remove(page.id)
        return f"removed draft: {page.title}"

    if action == "scan":
        text = (target or title or text or "")
        if not text.strip():
            return "scan needs text to check for private-data markers."
        violations = scan_private_data(text)
        if not violations:
            return "no private-data markers found."
        return ("private-data markers found: " + ", ".join(violations)
                + " — this must not go public.")

    return (f"unknown publicface action {action!r} — "
            + " | ".join(_ACTIONS))


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "publicface",
        description=(
            "Public face — the owner-approved publishing gate. Actions: "
            "status (counts + whether the API server actually serves "
            "/p/ right now); list, public (only the live pages + their "
            "/p/ links), draft <pack> (title + text = the page), show "
            "<id>, approve <id> / publish <id> (same gate — needs "
            "approve=true, the owner's explicit approval; the gate "
            "still refuses content carrying private-data markers), "
            "unpublish <id>, remove <id> (drafts only), scan <text> "
            "(check for private-data markers before drafting). "
            "Drafts are indistinguishable from missing on /p/; a page "
            "approved while the API server is down is stored public, "
            "not live — status says which."
        ),
        capability="publicface.manage",
        parameters={
            "action": "str — " + "|".join(_ACTIONS),
            "target": "str — page id/prefix, pack (draft), or text (scan)",
            "title": "str — page title (draft)",
            "text": "str — page content (draft)",
            "approve": "bool — approve only when true (default false)",
        },
    )
    def publicface(action: str = "list", target: str = "", title: str = "",
                   text: str = "", approve: bool = False) -> str:
        return run_publicface(context, action=action, target=target,
                              title=title, text=text, approve=approve)
    return None
