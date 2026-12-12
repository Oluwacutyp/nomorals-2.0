"""``nm ticket`` implementation, package-local.

``main(argv, context_factory)`` is the whole command; the cmdline
dispatch only registers the ``ticket`` verb and hands argv through
(``argv`` excludes the ``ticket`` word itself).

Verbs: ``list``, ``open <owner/repo> | <title> [| <body>]`` (or
``open <owner/repo> <title...>``), ``status <ref|owner/repo#n>``,
``comment <ref> | <text>``, ``close <ref>``, ``sync [ref]``.
``--json`` anywhere prints the operation dict. Exit codes: 0 ok,
1 not-found/failed, 2 usage, 3 GitHub not connected.
"""
from __future__ import annotations

import json
import sys
from typing import Any, Callable

from . import github as _github_mod
from . import surface

__all__ = ["main", "USAGE"]

USAGE = """usage: nm ticket list [--json]
       nm ticket open <owner/repo> | <title> [| <body>] [| type: X] [| labels: a, b]
       nm ticket status <ref|owner/repo#n> [--json]
       nm ticket comment <ref> | <text>
       nm ticket close <ref>
       nm ticket sync [ref] [--json]"""


def _emit(out: dict[str, Any], as_json: bool, text: str = "") -> int:
    if as_json:
        print(json.dumps(out, indent=2, default=str))
    elif text:
        print(text)
    if out.get("ok"):
        return 0
    if not as_json:
        print(out.get("error") or out.get("reason") or "ticket failed",
              file=sys.stderr)
    return 1


def main(argv: list[str],
         context_factory: Callable[[], Any] | Any) -> int:
    context = context_factory() if callable(context_factory) \
        else context_factory
    words = list(argv or [])
    as_json = "--json" in words
    words = [w for w in words if w != "--json"]
    verb = words[0].lower() if words else "list"
    rest = " ".join(words[1:]).strip()
    store = surface.build_store(context)

    if verb in ("list", "board"):
        links = store.list_all()
        return _emit(
            {"ok": True, "tickets": [link.to_dict() for link in links]},
            as_json, surface.render_ticket_board(links))
    if verb in ("help", "-h", "--help"):
        print(USAGE)
        return 0
    if verb == "status":
        if not rest:
            print("usage: nm ticket status <ref|owner/repo#n>",
                  file=sys.stderr)
            return 2
        link = surface.lookup_ticket(store, rest)
        if link is None:
            return _emit({"ok": False,
                          "error": f"no ticket {rest} on record"},
                         as_json)
        return _emit({"ok": True, "ticket": link.to_dict()}, as_json,
                     surface.render_ticket(link))

    engine = surface.build_engine(context)
    if engine is None:
        reason = _github_mod.github_not_connected_reason()
        if as_json:
            print(json.dumps({"ok": False, "error": reason}, indent=2))
        else:
            print(reason, file=sys.stderr)
        return 3

    if verb == "open":
        fields = [p.strip() for p in rest.split("|")]
        repo = fields[0].split()[0] if fields and fields[0] else ""
        if len(fields) > 1:
            title = fields[1]
            extras = fields[2:]
        else:
            # ``open owner/repo Title words`` (no pipes).
            title = fields[0][len(repo):].strip() if fields else ""
            extras = []
        body, ticket_type, labels = "", None, []
        for extra in extras:
            low = extra.lower()
            if low.startswith("type:"):
                ticket_type = extra.split(":", 1)[1].strip() or None
            elif low.startswith("labels:"):
                labels = [p.strip() for p in
                          extra.split(":", 1)[1].split(",") if p.strip()]
            elif not body:
                body = extra
            else:
                body += "\n" + extra
        out = engine.open_ticket(
            store, repo=repo, title=title, body=body,
            origin_platform="cli", origin_chat="cli",
            ticket_type=ticket_type, labels=labels)
        text = ""
        if out.get("ok"):
            link = store.get(out["ref"])
            if link is not None:
                text = surface.render_open_result(
                    link, {"url": out.get("issue_url", "")})
        return _emit(out, as_json, text)
    if verb == "comment":
        ref, _, text = rest.partition("|")
        if not ref.strip() or not text.strip():
            print("usage: nm ticket comment <ref> | <text>",
                  file=sys.stderr)
            return 2
        link = surface.lookup_ticket(store, ref.strip())
        out = engine.post_comment(
            store, link.ref if link else ref.strip(),
            author="cli", text=text.strip())
        return _emit(out, as_json,
                     f"posted to {out.get('repo')}"
                     f"#{out.get('issue_number')} as comment "
                     f"{out.get('comment_id')}"
                     if out.get("ok") else "")
    if verb == "close":
        if not rest:
            print("usage: nm ticket close <ref>", file=sys.stderr)
            return 2
        link = surface.lookup_ticket(store, rest)
        out = engine.close_ticket(store, link.ref if link else rest,
                                  by="cli")
        return _emit(out, as_json,
                     f"ticket {out.get('ref')} closed — "
                     f"{out.get('repo')}#{out.get('issue_number')}"
                     if out.get("ok") else "")
    if verb == "sync":
        if rest:
            link = surface.lookup_ticket(store, rest)
            out = engine.sync_ticket(store, link.ref if link else rest)
        else:
            out = engine.sync_all(store)
        return _emit(out, as_json,
                     f"synced {out.get('synced', 0)} ticket(s), "
                     f"{out.get('posted', 0)} update(s) posted"
                     if out.get("ok") else "")
    print(f"unknown ticket verb: {verb}\n{USAGE}", file=sys.stderr)
    return 2
