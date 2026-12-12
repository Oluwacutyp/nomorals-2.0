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

__all__ = ["publicface_store", "register", "run_publicface"]

_ACTIONS = ("list", "draft", "show", "approve", "unpublish", "remove",
            "scan", "public")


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

    if action == "approve":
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
        return f"published: {page.title} — live at /p/{page.slug}."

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
            "list, public (only the live pages + their /p/ links), "
            "draft <pack> (title + text = the page), show <id>, approve "
            "<id> (needs approve=true — the owner's explicit approval; "
            "the gate still refuses content carrying private-data "
            "markers), unpublish <id>, remove <id> (drafts only), scan "
            "<text> (check for private-data markers before drafting). "
            "Drafts are indistinguishable from missing on /p/."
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
