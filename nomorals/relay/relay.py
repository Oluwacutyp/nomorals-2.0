"""The ticket relay engine: Discord tickets ↔ GitHub issues.

The engine owns the loop and nothing else. It takes its two seams
as arguments — a GitHub client with the issue surface
(``create_issue`` / ``comment_issue`` / ``get_issue`` /
``list_issue_comments`` / ``close_issue``, the
:class:`nomorals.connectors.github.GitHubConnector` shape) and a
``send(chat_key, text)`` callable for posting back to Discord (the
live chat gateway's ``send``, resolved by the caller) — so tests ride
fakes and the layering test stays green, the same discipline as
``social.cross_relay``.

The loop, in both directions:

* **Discord → GitHub** (``open_ticket`` / ``post_comment``): a
  ticket is filed as an issue whose body carries the submission
  marker; a Discord reply becomes an issue comment carrying the
  relay footer. The link is written *before* the issue is created,
  so a refused create leaves a ``failed`` link with the reason —
  never a fabricated issue link, never a second filing for the
  same ticket ref.
* **GitHub → Discord** (``sync_ticket`` / ``sync_all``): the issue
  is polled (upstream's own sync is polling too — its GitHub
  webhook is optional; Devon has no public webhook endpoint, so
  polling is the honest shape here). New comments and state changes
  are posted back to the ticket's origin channel, each exactly
  once: seen comment ids are recorded, and the relay's own
  comments (they carry the footer) are never echoed back. With no
  ``send`` callable the events are queued on the link as
  ``pending_posts`` and delivered by the next sync that has one.
* **Close** (``close_ticket``): closes the issue and notes it in
  the Discord channel; closing an already-closed ticket answers
  honestly instead of failing.

Every method returns ``{"ok": True, ...}`` or
``{"ok": False, "reason": ...}`` — a bad ticket, a refused create,
a dead issue never raises, never silently drops.
"""
from __future__ import annotations

import os
import re
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from . import content as _content
from .store import RelayError, TicketLink, TicketRelayStore

__all__ = ["RELAY_COMMENT_FOOTER", "RelayEngine"]

#: Footer on every comment the relay posts to GitHub from Discord.
#: The sync reads it back to tell its own echoes from human comments.
RELAY_COMMENT_FOOTER = "— relayed from Discord by Devon"

#: ``owner/name`` — the only repo shape GitHub accepts here.
_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")

#: Default chars of a GitHub comment body riding back to Discord.
#: A display default, not a cap: NM_RELAY_COMMENT_PREVIEW=0 sends
#: the whole comment (see relay.config).
_COMMENT_PREVIEW = 500


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _learn(action: str, success: bool, *, detail: str = "",
           latency_ms: float | None = None,
           status: str | None = None) -> None:
    """Department learning, true labels, fail-open.

    A refused create / dead sync is failure, never dressed as
    filed/synced.  Detail never carries ticket bodies or comments.
    """
    try:
        from ..core.department_learning import record_outcome

        record_outcome("relay", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — learning is fail-open
        pass


def _sync_workers(workers: int | None, items: int,
                  owner: bool = False) -> int:
    """Sync lane width: explicit > NM_RELAY_WORKERS > tune > work.

    ``0`` from the owner = unlimited (a lane per ticket); an
    owner-interactive sync likewise never queues.  Capability is
    invariant across profiles — only width adapts.
    """
    if owner and workers is None:
        return max(1, items)
    chosen = workers
    if chosen is None:
        raw = (os.environ.get("NM_RELAY_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        try:
            from ..core.runtune import build_tune

            sizing = build_tune().sizing
            chosen = max(int(sizing.tool_batch_width),
                         int(sizing.background_width))
        except Exception:  # noqa: BLE001 — sizing is advisory
            chosen = None
    if chosen is None or chosen <= 0:
        chosen = max(8, (os.cpu_count() or 4) * 4, items)
    return max(1, min(int(chosen), max(1, items)))


class RelayEngine:
    """One relay: a GitHub client, a Discord send, and the loop."""

    def __init__(self, github: Any, *,
                 send: Callable[[str, str], Any] | None = None,
                 comment_preview: int | None = None) -> None:
        self.github = github
        self.send = send
        if comment_preview is None:
            from .config import RelayConfig

            comment_preview = RelayConfig.from_env().comment_preview
        self.comment_preview = max(0, int(comment_preview))

    # ── Discord → GitHub ──────────────────────────────────────

    def open_ticket(
        self, store: TicketRelayStore, *, repo: str, title: str,
        body: str = "", reporter: str = "", reporter_id: str = "",
        origin_platform: str = "discord", origin_chat: str = "",
        origin_thread: str = "", ticket_type: str | None = None,
        labels: list[str] | None = None,
        ref: str | None = None,
    ) -> dict[str, Any]:
        """File a ticket as a GitHub issue; idempotent per ticket ref.

        ``ref`` is the ticket's own id when the caller already minted
        one (a retry replays the same ref and gets the same issue
        back); without one the store mints it. The link is written
        first, so a refused create is a ``failed`` link with the
        reason, never a fabricated URL.
        """
        repo = _clean(repo)
        title = _clean(title)
        if not repo or not _REPO_RE.match(repo):
            return {"ok": False, "reason": (
                "a ticket needs a repo like owner/name — "
                f"got {repo!r}" if repo else
                "a ticket needs a repo like owner/name")}
        if not title:
            return {"ok": False, "reason": "a ticket needs a title"}
        if ref:
            existing = store.get(ref)
            if existing is not None and existing.state == "open":
                return {"ok": True, "ref": existing.ref,
                        "repo": existing.repo,
                        "reporter": existing.reporter,
                        "issue_number": existing.issue_number,
                        "issue_url": existing.issue_url,
                        "already": True}
            if existing is not None and existing.state == "failed":
                ref = None  # a failed filing re-files under a fresh ref
        if ref is None:
            try:
                ref = store.mint_ref()
            except RelayError as exc:
                return {"ok": False, "reason": str(exc)}
        link = TicketLink(
            ref=ref, repo=repo, title=title,
            reporter=_clean(reporter), reporter_id=_clean(reporter_id),
            origin_platform=_clean(origin_platform) or "discord",
            origin_chat=_clean(origin_chat),
            origin_thread=_clean(origin_thread),
            state="open",
        )
        try:
            store.add(link)
        except RelayError as exc:
            return {"ok": False, "reason": str(exc)}
        app_name = repo.split("/", 1)[1]
        issue_title = _content.build_issue_title(
            app_name, title, type_prefix=ticket_type)
        issue_body = _content.build_issue_body(
            ref=ref, app_name=app_name, title=title,
            description=body,
            reporter_display_name=link.reporter or "Discord member",
            reporter_discord_id=link.reporter_id,
            submitted_at=datetime.now(UTC),
            channel_id=link.origin_chat.split(":", 1)[-1]
            if ":" in link.origin_chat else link.origin_chat,
            ticket_type=ticket_type,
        )
        try:
            issue = self.github.create_issue(
                repo, issue_title, body=issue_body,
                labels=[labels] if isinstance(labels, str) else list(labels or []))
        except Exception as exc:  # noqa: BLE001 - the client is opaque
            from .config import RelayConfig

            reason = RelayConfig.from_env().clip_reason(exc)
            store.record_failure(ref, reason, kind="create")
            _learn("open_ticket", False, detail="create refused")
            return {"ok": False, "ref": ref, "repo": repo,
                    "reporter": link.reporter, "reason": reason}
        link.issue_number = int(issue.get("number") or 0)
        link.issue_url = str(issue.get("url") or "")
        link.last_issue_state = str(issue.get("state") or "open")
        link.last_comment_count = int(issue.get("comments") or 0)
        store.update(link)
        _learn("open_ticket", True)
        return {"ok": True, "ref": ref, "repo": link.repo,
                "reporter": link.reporter,
                "issue_number": link.issue_number,
                "issue_url": link.issue_url}

    def post_comment(self, store: TicketRelayStore, ref: str, *,
                     author: str = "", text: str = "") -> dict[str, Any]:
        """Post a Discord reply to the ticket's GitHub issue."""
        link = store.get(ref)
        if link is None:
            return {"ok": False,
                    "reason": f"no ticket {ref} on record"}
        if link.state == "failed" or not link.issue_number:
            return {"ok": False,
                    "reason": f"ticket {ref} was never filed — "
                              "its issue create failed"}
        text = _clean(text)
        if not text:
            return {"ok": False, "reason": "a comment needs text"}
        who = _clean(author) or link.reporter or "Discord member"
        body = (
            f"{who} (via Discord):\n\n"
            f"{_content.neutralize_github_mentions(text)}\n\n"
            f"{RELAY_COMMENT_FOOTER}"
        )
        try:
            comment = self.github.comment_issue(
                link.repo, link.issue_number, body)
        except Exception as exc:  # noqa: BLE001 - the client is opaque
            from .config import RelayConfig

            reason = RelayConfig.from_env().clip_reason(exc)
            store.record_failure(ref, reason, kind="comment")
            return {"ok": False, "ref": link.ref, "repo": link.repo,
                    "issue_number": link.issue_number,
                    "reason": reason}
        link.last_comment_count += 1
        store.update(link)
        return {"ok": True, "ref": ref, "repo": link.repo,
                "issue_number": link.issue_number,
                "comment_id": comment.get("id") if isinstance(
                    comment, dict) else None}

    # ── GitHub → Discord ──────────────────────────────────────

    def _deliver(self, link: TicketLink, text: str) -> bool:
        """Post one sync event to the ticket's origin channel.

        With no send callable the event queues on the link as a
        pending post for the next sync that has one; a failed send
        queues too. Returns True only when the text went out.
        """
        if self.send is None:
            link.pending_posts.append(text)
            return False
        try:
            result = self.send(link.origin_chat, text)
        except Exception:  # noqa: BLE001 - the gateway is opaque
            link.pending_posts.append(text)
            return False
        ok = True
        if isinstance(result, dict):
            ok = bool(result.get("ok", True))
        elif hasattr(result, "ok"):
            ok = bool(result.ok)
        if not ok:
            link.pending_posts.append(text)
            return False
        return True

    def sync_ticket(self, store: TicketRelayStore,
                    ref: str) -> dict[str, Any]:
        """Pull one ticket's issue state/comments back to Discord.

        New human comments and state changes are posted exactly
        once; a second sync posts nothing. The relay's own comments
        (footer) are never echoed back.
        """
        link = store.get(ref)
        if link is None:
            return {"ok": False, "ref": ref,
                    "reason": f"no ticket {ref} on record"}
        if link.state == "failed" or not link.issue_number:
            return {"ok": False, "ref": link.ref,
                    "reason": f"ticket {ref} was never filed — "
                              "its issue create failed"}
        try:
            # Issue + comments are independent GitHub calls: fetch
            # concurrently, never serially behind each other.
            with ThreadPoolExecutor(
                    max_workers=2,
                    thread_name_prefix="relay-fetch", work_kind="io") as pool:
                issue_fut = pool.submit(
                    self.github.get_issue, link.repo, link.issue_number)
                comments_fut = pool.submit(
                    self.github.list_issue_comments,
                    link.repo, link.issue_number)
                issue = issue_fut.result()
                comments = comments_fut.result()
        except Exception as exc:  # noqa: BLE001 - the client is opaque
            from .config import RelayConfig

            reason = RelayConfig.from_env().clip_reason(exc)
            store.record_failure(ref, reason, kind="sync")
            return {"ok": False, "ref": link.ref, "repo": link.repo,
                    "issue_number": link.issue_number,
                    "synced": 0, "reason": reason}
        posted = 0
        pending = list(link.pending_posts)
        link.pending_posts = []
        for text in pending:
            if self._deliver(link, text):
                posted += 1
        new_state = str(issue.get("state") or "")
        if new_state and new_state != link.last_issue_state:
            if self._deliver(
                    link,
                    f"Ticket {link.ref}: {link.repo}#{link.issue_number} "
                    f"is now {new_state}."):
                posted += 1
            link.last_issue_state = new_state
        seen = {str(c) for c in link.seen_comment_ids}
        for comment in comments or []:
            cid = str(comment.get("id", ""))
            body = str(comment.get("body", "") or "")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            if RELAY_COMMENT_FOOTER in body:
                continue
            author = (comment.get("user") or {}).get("login", "")
            preview = body.strip().replace("\n", " ")
            if (self.comment_preview
                    and len(preview) > self.comment_preview):
                preview = preview[:self.comment_preview] + "…"
            who = f" by {author}" if author else ""
            if self._deliver(
                    link,
                    f"New comment on {link.repo}#{link.issue_number}"
                    f"{who}: {preview}"):
                posted += 1
        link.seen_comment_ids = sorted(seen)
        link.last_comment_count = len(comments or [])
        link.last_issue_state = new_state or link.last_issue_state
        link.last_synced_at = time.time()
        store.update(link)
        return {"ok": True, "ref": link.ref, "repo": link.repo,
                "issue_number": link.issue_number,
                "synced": 1, "posted": posted}

    def sync_all(self, store: TicketRelayStore, *,
                 refs: Any = None, workers: int | None = None,
                 owner: bool = False) -> dict[str, Any]:
        """Sync open tickets in parallel lanes; serial queue killed.

        Per-ticket FIFO and per-origin-chat FIFO (posts to one
        channel stay ordered), different tickets/chats in parallel
        on ``PriorityLaneExecutor`` lanes with a reserved
        owner-interactive lane, aging and backpressure — no ticket
        waits behind the slowest GitHub call.  ``workers=1`` is
        the explicit serial posture (proof/comparison); the owner
        override ``NM_RELAY_WORKERS=0`` means a lane per ticket.
        One dead ticket never kills the rest; results keep the
        store's ticket order.
        """
        started = time.perf_counter()
        if isinstance(refs, str):
            refs = [refs]  # one ref, never char-split
        if refs is None:
            links = store.list_all(state="open")
        else:
            links = [link for ref in refs
                     if (link := store.get(str(ref))) is not None]

        def one(link: TicketLink) -> dict[str, Any]:
            try:
                return self.sync_ticket(store, link.ref)
            except Exception as exc:  # noqa: BLE001 - never kill the run
                return {"ok": False, "ref": link.ref,
                        "reason": str(exc)}

        if not links:
            results = []
        elif _sync_workers(workers, len(links), owner) == 1 \
                or len(links) == 1:
            results = [one(link) for link in links]
        else:
            from ..core.lanes import INTERACTIVE, STANDARD
            from ..core.lanes import PriorityLaneExecutor

            width = _sync_workers(workers, len(links), owner)
            lanes = PriorityLaneExecutor(
                workers=width, thread_name_prefix="relay-sync", work_kind="io")
            try:
                futures = [
                    lanes.submit(
                        one, link,
                        priority=INTERACTIVE if owner else STANDARD,
                        key=f"chat:{link.origin_chat or link.ref}")
                    for link in links]
                results = [fut.result() for fut in futures]
            finally:
                lanes.shutdown(wait=True)
        posted = sum(int(r.get("posted", 0) or 0) for r in results)
        synced = sum(1 for r in results if r.get("ok"))
        _learn("sync_all", synced == len(results),
               detail=f"synced={synced} failed={len(results) - synced}",
               latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": True, "synced": synced,
                "failed": len(results) - synced,
                "posted": posted, "results": results}

    def deliver_pending(self, store: TicketRelayStore,
                        ref: str) -> dict[str, Any]:
        """Flush one ticket's queued pending posts, in order.

        Posts that still cannot go out stay queued (named
        remaining count), never dropped.
        """
        link = store.get(ref)
        if link is None:
            return {"ok": False, "ref": ref,
                    "reason": f"no ticket {ref} on record",
                    "delivered": 0, "remaining": 0}
        pending = list(link.pending_posts)
        link.pending_posts = []
        delivered = 0
        for text in pending:  # per-ticket FIFO order
            if self._deliver(link, text):
                delivered += 1
        remaining = len(link.pending_posts)
        store.update(link)
        _learn("deliver_pending", remaining == 0,
               detail=f"delivered={delivered} remaining={remaining}")
        return {"ok": remaining == 0, "ref": ref,
                "delivered": delivered, "remaining": remaining}

    def close_ticket(self, store: TicketRelayStore, ref: str, *,
                     by: str = "") -> dict[str, Any]:
        """Close the ticket's issue and note it in the Discord channel."""
        link = store.get(ref)
        if link is None:
            return {"ok": False,
                    "reason": f"no ticket {ref} on record"}
        if link.state == "closed":
            return {"ok": True, "ref": ref, "already": True,
                    "repo": link.repo,
                    "issue_number": link.issue_number}
        if link.state == "failed" or not link.issue_number:
            return {"ok": False,
                    "reason": f"ticket {ref} was never filed — "
                              "its issue create failed"}
        try:
            self.github.close_issue(link.repo, link.issue_number)
        except Exception as exc:  # noqa: BLE001 - the client is opaque
            from .config import RelayConfig

            reason = RelayConfig.from_env().clip_reason(exc)
            store.record_failure(ref, reason, kind="close")
            return {"ok": False, "ref": link.ref, "repo": link.repo,
                    "issue_number": link.issue_number,
                    "reason": reason}
        link.state = "closed"
        link.last_issue_state = "closed"
        store.update(link)
        who = f" by {_clean(by)}" if _clean(by) else ""
        self._deliver(
            link,
            f"Ticket {link.ref} closed{who}: "
            f"{link.repo}#{link.issue_number}.")
        store.update(link)
        return {"ok": True, "ref": ref, "repo": link.repo,
                "issue_number": link.issue_number}
