"""Ticket-relay surfaces: designed renders + the /ticket handler.

Renders are designed system messages (framed card, copyable
backticked commands, one line per real ticket). The plain
``render_*`` functions return text (the brain tool and CLI ride
them); the ``*_message`` variants and :func:`control_ticket`
return ActionableMessages with inline buttons matching what is on
screen, plus Home — the shape the chat handler already returns.

Construction is shared here (``build_store`` / ``build_engine``)
so chat, tool, CLI and tick all resolve the store, the GitHub
client and the Discord send the same way, including the injected
test seams (``context._ticket_relay_store``, ``context._ticket_github``,
``context._ticket_send``).
"""
from __future__ import annotations

import re
from typing import Any

from .config import RelayConfig
from .store import TicketLink, TicketRelayStore, ticket_relay_path

__all__ = [
    "build_engine", "build_store", "control_ticket", "lookup_ticket",
    "VERBS",
    "render_open_result", "render_ticket", "render_ticket_board",
    "render_ticket_board_message", "render_ticket_message",
]

_STATE_GLYPH = {"open": "🟢", "closed": "⚪", "failed": "🔴"}
_ISSUE_REF_RE = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")


def build_store(context: Any) -> TicketRelayStore:
    injected = getattr(context, "_ticket_relay_store", None)
    if injected is not None:
        return injected() if callable(injected) else injected
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) and extras.get("ticket_relay_store"):
        store = extras["ticket_relay_store"]
        return store() if callable(store) else store
    return TicketRelayStore(
        ticket_relay_path(getattr(context, "settings", None)))


def _send_fn(context: Any) -> Any | None:
    injected = getattr(context, "_ticket_send", None)
    if injected is not None:
        return injected
    try:
        from ..agents.notifier import resolve_gateway
    except Exception:  # noqa: BLE001 - no gateway, no send
        return None
    gateway = resolve_gateway(context)
    if gateway is None:
        return None

    def _send(chat_key: str, text: str) -> Any:
        platform = str(chat_key or "").split(":", 1)[0] or "discord"
        return gateway.send(platform, chat_key, text)

    return _send


def build_engine(context: Any) -> Any | None:
    """The relay engine, or None when GitHub is not connected."""
    from . import github as _github_mod
    from .relay import RelayEngine

    client = getattr(context, "_ticket_github_client", None)
    if client is None:
        client = _github_mod.github_client(context)
    if client is None:
        return None
    return RelayEngine(client, send=_send_fn(context))


def lookup_ticket(store: TicketRelayStore,
                  ref: str) -> TicketLink | None:
    """By ref/prefix/#number, or ``owner/repo#number`` (find_by_issue
    — the issue is how a human names the ticket)."""
    ref = (ref or "").strip()
    match = _ISSUE_REF_RE.match(ref)
    if match:
        return store.find_by_issue(match.group(1), int(match.group(2)))
    return store.get(ref)


def _card(title: str, lines: list[str],
          commands: list[str] | None = None) -> str:
    body = [f"╭─ 🎫 {title}"]
    body += [f"│ {line}" if line else "│" for line in lines]
    if commands:
        body.append("│")
        body += [f"│ `{cmd}`" for cmd in commands]
    body.append("╰─")
    return "\n".join(body)


def _issue_label(link: TicketLink) -> str:
    return (f"{link.repo}#{link.issue_number}"
            if link.issue_number else f"{link.repo} (not filed)")


def render_ticket_board(links: list[TicketLink]) -> str:
    """Every ticket, one line each: ref, repo#issue, state, reporter."""
    if not links:
        return _card("Tickets", ["No tickets on record yet — file one with:"],
                     ["/ticket open <owner/repo> | <title>"])
    cfg = RelayConfig.from_env()
    shown = links[:cfg.board_limit] if cfg.board_limit else links
    lines = []
    for link in shown:
        pending = (f" · {len(link.pending_posts)} pending"
                   if link.pending_posts else "")
        lines.append(
            f"{_STATE_GLYPH.get(link.state, '•')} {link.ref} · "
            f"{_issue_label(link)} · {link.state} · "
            f"{link.title or '(no title)'} · by "
            f"{link.reporter or 'Discord member'}{pending}")
    if len(shown) < len(links):
        lines.append(f"… +{len(links) - len(shown)} more "
                     "(NM_RELAY_BOARD_LIMIT=0 shows all)")
    return _card(f"Tickets · Discord → GitHub ({len(links)})", lines,
                 ["/ticket status <ref>",
                  "/ticket open <owner/repo> | <title>", "/ticket sync"])


def render_ticket(link: TicketLink) -> str:
    """One ticket whole: link, origin, state, sync state, failures."""
    issue = (link.issue_url or
             (f"{link.repo}#{link.issue_number}"
              if link.issue_number else "not filed"))
    lines = [
        f"{_STATE_GLYPH.get(link.state, '•')} {link.ref} — "
        f"{link.title or '(no title)'}",
        f"Issue · {issue}",
        f"State · {link.state}"
        + (f" (GitHub: {link.last_issue_state})"
           if link.last_issue_state else ""),
        f"From · {link.origin_platform}:{link.origin_chat or '?'}"
        + (f" · reported by {link.reporter}" if link.reporter else ""),
        f"Comments seen · {link.last_comment_count}",
    ]
    if link.pending_posts:
        lines.append(f"Pending posts · {len(link.pending_posts)}")
    if link.failures:
        last = link.failures[-1]
        kind = f" [{last['kind']}]" if last.get("kind") else ""
        lines.append(f"Last failure{kind} · {last['reason']}")
    return _card(f"Ticket {link.ref}", lines,
                 [f"/ticket comment {link.ref} | <text>",
                  f"/ticket sync {link.ref}",
                  f"/ticket close {link.ref}", "/ticket list"])


def render_open_result(link: TicketLink, issue: dict) -> str:
    """What the filer hears back: the issue link, never a bare number."""
    url = issue.get("url") or link.issue_url or ""
    lines = [f"✓ {link.ref} filed: {link.repo}#{link.issue_number}"]
    if url:
        lines.append(url)
    if link.reporter:
        lines.append(f"reported by {link.reporter}")
    lines.append("Replies here go to the issue; issue comments "
                 "come back here.")
    return _card("Ticket filed", lines,
                 [f"/ticket status {link.ref}",
                  f"/ticket comment {link.ref} | <text>", "/ticket list"])


def _btn(label: str, command: str):
    if len(command.encode("utf-8")) > 44:
        return None
    return (label, command)


def _rows(pairs: list) -> list:
    from ..social.chat.tgbot_buttons import HOME_BUTTON

    clean = [p for p in pairs if p]
    rows = [clean[i:i + 2] for i in range(0, len(clean), 2)]
    rows.append([HOME_BUTTON])
    return rows


def _message(text: str, buttons: list):
    from ..social.chat.tgbot_buttons import actionable

    return actionable(text, _rows(buttons))


def render_ticket_board_message(links: list[TicketLink]):
    cfg = RelayConfig.from_env()
    shown = links[:cfg.board_limit] if cfg.board_limit else links
    buttons = [_btn(f"🎫 {link.ref}", f"/ticket status {link.ref}")
               for link in shown]
    buttons += [_btn("🔄 Sync all", "/ticket sync"),
                _btn("🎫 Tickets", "/ticket list")]
    return _message(render_ticket_board(links), buttons)


def render_ticket_message(link: TicketLink):
    return _message(render_ticket(link), [
        _btn("🔄 Sync", f"/ticket sync {link.ref}"),
        _btn("✖ Close", f"/ticket close {link.ref}"),
        _btn("🎫 Tickets", "/ticket list"),
    ])


VERBS = ("list", "board", "help", "status", "open", "comment",
         "close", "sync", "refile", "pending")


def _learn(verb: str, success: bool, *, detail: str = "",
           status: str | None = None) -> None:
    """True-label learning for the chat surface (wave-12E remainder:
    engine/department already learned; /ticket bypassed it).
    Verb only — ticket text/reporter never recorded."""
    try:
        from ..core.department_learning import record_outcome
        record_outcome("relay", f"surface_{verb or 'unknown'}",
                       success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks chat
        pass


_HELP_LINES = [
    "Discord tickets filed as GitHub issues, both ways.",
    "list — the board · status <ref|owner/repo#n> — one ticket",
    "open <owner/repo> | <title> [| <body>] [| type: X]",
    "     [| labels: a, b] — file this channel's ticket",
    "comment <ref> | <text> — a reply here → an issue comment",
    "close <ref> — close the issue, note it here",
    "sync [ref] — pull issue comments/state back now",
    "refile — re-file every failed ticket under a fresh ref",
    "pending [ref] — flush queued Discord posts now",
    "(the hourly tick does it on its own)",
]


def control_ticket(tail: str, *, context: Any, chat: Any = None,
                   reporter: str = "", reporter_id: str = "") -> Any:
    """``/ticket`` chat handler. Returns an ActionableMessage.

    Coordinator wiring: delegate the runtime's ``_control_ticket``
    here, passing the chat key and the sender's display name/id as
    ``reporter``/``reporter_id`` (so the board stops showing a
    blank reporter).
    """
    from . import github as relay_github

    chat_key = chat if isinstance(chat, str) else str(
        getattr(chat, "chat_key", "") or "")
    store = build_store(context)
    tail = (tail or "").strip()
    verb, _, rest = tail.partition(" ")
    verb = verb.lower()
    rest = rest.strip()
    board_btn = [_btn("🎫 Tickets", "/ticket list")]

    if not tail or verb in ("list", "board"):
        _learn("list", True)
        return render_ticket_board_message(store.list_all())
    if verb in ("help", "?"):
        return _message(
            _card("Tickets · help", _HELP_LINES,
                  ["/ticket list", "/ticket open <owner/repo> | <title>"]),
            board_btn + [_btn("🔄 Sync all", "/ticket sync")])
    if verb == "status":
        link = lookup_ticket(store, rest)
        if link is None:
            _learn("status", False, detail="no such ticket")
            return _message(
                _card("Ticket", [f"no ticket {rest} on record"],
                      ["/ticket list"]), board_btn)
        return render_ticket_message(link)

    if verb == "open":
        _f = [p.strip() for p in rest.split("|")]
        if not (_f and "/" in _f[0]) or len(_f) < 2 or not _f[1]:
            _learn("open", False, detail="missing repo/title")
            return _message(
                _card("Ticket",
                      ["✗ name the repo and title: "
                       "/ticket open <owner/repo> | <title>"],
                      ["/ticket list"]), board_btn)
    engine = build_engine(context)
    if engine is None:
        _learn(verb, False, status="denied",
               detail="github not connected (access path)")
        return _message(
            _card("Tickets",
                  [relay_github.github_not_connected_reason()],
                  ["/connect github", "/ticket list"]), board_btn)

    if verb == "open":
        fields = [p.strip() for p in rest.split("|")]
        repo = fields[0] if fields else ""
        title = fields[1] if len(fields) > 1 else ""
        body, ticket_type, labels = "", None, []
        for extra in fields[2:]:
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
            reporter=reporter, reporter_id=reporter_id,
            origin_platform=chat_key.split(":", 1)[0] or "discord",
            origin_chat=chat_key, ticket_type=ticket_type, labels=labels)
        _learn("open", bool(out.get("ok")),
               detail="" if out.get("ok") else "file failed")
        if not out.get("ok"):
            return _message(
                _card("Ticket", [f"✗ couldn't file that ticket: "
                                 f"{out.get('reason', '')}"],
                      ["/ticket list"]), board_btn)
        link = store.get(out["ref"])
        if link is None:
            return _message(
                _card("Ticket filed",
                      [f"✓ {out.get('repo')}#{out.get('issue_number')}"],
                      ["/ticket list"]), board_btn)
        return _message(
            render_open_result(link, {"url": out.get("issue_url", "")}),
            [_btn("🎫 Status", f"/ticket status {link.ref}")] + board_btn)

    if verb == "comment":
        ref, _, text = rest.partition("|")
        link = lookup_ticket(store, ref.strip())
        out = engine.post_comment(
            store, link.ref if link else ref.strip(),
            author=reporter, text=text.strip())
        if not out.get("ok"):
            return _message(
                _card("Ticket", [f"✗ couldn't post that: "
                                 f"{out.get('reason', '')}"],
                      ["/ticket list"]), board_btn)
        return _message(
            _card("Ticket",
                  [f"✓ posted to {out.get('repo')}"
                   f"#{out.get('issue_number')} as comment "
                   f"{out.get('comment_id')}."],
                  [f"/ticket status {out.get('ref')}", "/ticket list"]),
            [_btn("🎫 Status", f"/ticket status {out.get('ref')}")]
            + board_btn)

    if verb == "close":
        link = lookup_ticket(store, rest)
        out = engine.close_ticket(
            store, link.ref if link else rest, by=reporter)
        _learn("close", bool(out.get("ok")),
               detail="" if out.get("ok") else "close failed")
        if not out.get("ok"):
            return _message(
                _card("Ticket", [f"✗ couldn't close that: "
                                 f"{out.get('reason', '')}"],
                      ["/ticket list"]), board_btn)
        return _message(
            _card("Ticket",
                  [f"✓ ticket {out.get('ref')} closed — "
                   f"{out.get('repo')}#{out.get('issue_number')} is "
                   "closed on GitHub."],
                  ["/ticket list"]), board_btn)

    if verb == "sync":
        if rest:
            link = lookup_ticket(store, rest)
            out = engine.sync_ticket(store, link.ref if link else rest)
        else:
            out = engine.sync_all(store)
        _learn("sync", bool(out.get("ok")),
               detail=f"failed={out.get('failed', 0)}")
        if not out.get("ok"):
            return _message(
                _card("Ticket sync",
                      [f"✗ sync couldn't run: {out.get('reason', '')}"],
                      ["/ticket list"]), board_btn)
        lines = [f"✓ synced {out.get('synced', 0)} ticket(s) — "
                 f"{out.get('posted', 0)} update(s) posted to Discord."]
        if out.get("failed"):
            lines.append(f"⚠ {out['failed']} ticket(s) failed — "
                         "they stay open and retry next tick.")
        return _message(
            _card("Ticket sync", lines, ["/ticket list"]),
            board_btn + [_btn("🔄 Sync all", "/ticket sync")])

    if verb == "refile":
        from .department import refile_failed
        results = refile_failed(engine, store, owner=True)
        ok_n = sum(1 for r in results
                   if isinstance(r, dict) and r.get("ok"))
        _learn("refile", ok_n == len(results),
               detail=f"refiled={ok_n} failed={len(results) - ok_n}")
        lines = [f"✓ re-filed {ok_n} failed ticket(s)."] if results \
            else ["no failed tickets to re-file."]
        if len(results) - ok_n:
            lines.append(f"⚠ {len(results) - ok_n} still failing — "
                         "they stay on record.")
        return _message(_card("Ticket refile", lines,
                              ["/ticket list"]), board_btn)

    if verb == "pending":
        if rest:
            link = lookup_ticket(store, rest)
            out = engine.deliver_pending(
                store, link.ref if link else rest)
            _learn("pending", bool(out.get("ok")),
                   detail=f"delivered={out.get('delivered', 0)} "
                          f"remaining={out.get('remaining', 0)}")
            lines = [f"✓ delivered {out.get('delivered', 0)} queued "
                     f"post(s); {out.get('remaining', 0)} remaining."]
            if not out.get("ok") and out.get("reason"):
                lines = [f"✗ {out['reason']}"]
            return _message(_card("Ticket pending", lines,
                                  ["/ticket list"]), board_btn)
        from .department import deliver_pending_many
        out = deliver_pending_many(engine, store, owner=True)
        _learn("pending", bool(out.get("ok")),
               detail=f"delivered={out.get('delivered', 0)} "
                      f"remaining={out.get('remaining', 0)}")
        return _message(
            _card("Ticket pending",
                  [f"✓ delivered {out.get('delivered', 0)} queued "
                   f"post(s); {out.get('remaining', 0)} remaining."],
                  ["/ticket list"]), board_btn)

    _learn(verb or "unknown", False, detail="unknown verb")
    return _message(
        _card("Tickets", [f"unknown verb: {verb}", *_HELP_LINES],
              ["/ticket list", "/ticket help"]), board_btn)
